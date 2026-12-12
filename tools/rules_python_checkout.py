"""Prepare a rules_python checkout: a base ref plus a set of pull requests.

The checkout is in the gitignored `.rules_python/src` and is what
`run_all.sh --base REF --fix ID` passes to `--rules-python`.

    python3 tools/rules_python_checkout.py --base main --fix 4636 --fix 4637

The base is `main` (the default), `release` (the release in manifest.json),
`latest-release` (the highest release tag) or any ref or commit of
bazel-contrib/rules_python.

A pull request is applied as one three-way merge of its head onto the current
state, with the merge base of the head and the upstream `main` as the common
ancestor. In other words the net change of the pull request since it left
`main` is cherry-picked as a single commit:

* The commits are not cherry-picked one by one, because that fails for a pull
  request that has merged `main` into itself and replays the conflicts that
  its later commits resolve.
* The head is not merged with `git merge`, because for a base that is older
  than the pull request, e.g. a release tag, that would also bring in all of
  `main` up to where the pull request has branched off.
* For a stacked pull request the head contains everything below it in the
  stack, so applying the top applies the whole stack.

A pull request whose change is already in the base is reported as not applied.
A conflict is an error that names the pull request and the files.
"""

import argparse
import json
import os
import re
import subprocess
import sys

import fixes as fixes_lib
import manifest as manifest_lib

ROOT = manifest_lib.ROOT
DEST = ROOT / ".rules_python" / "src"

_IDENTITY = {
    "GIT_AUTHOR_NAME": "rules_python testbed",
    "GIT_AUTHOR_EMAIL": "testbed@localhost",
    "GIT_COMMITTER_NAME": "rules_python testbed",
    "GIT_COMMITTER_EMAIL": "testbed@localhost",
}


class Error(Exception):
    """The checkout could not be prepared."""


def _url(repo):
    return f"https://github.com/{repo}.git"


def _git(dest, *args, check=True):
    proc = subprocess.run(
        ["git", "-C", str(dest), *args],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ | _IDENTITY,
    )
    if check and proc.returncode:
        raise Error(f"git {' '.join(args)} failed:\n{proc.stderr.strip()}")
    return proc


def _rev(dest, ref):
    return _git(dest, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").stdout.strip()


def _resolve_base(dest, upstream, base):
    """Returns the commit of the base and a short name for it."""
    if base == "main":
        return _rev(dest, "refs/remotes/origin/main"), "main"
    if base == "release":
        base = manifest_lib.load()["rules_python_baselines"]["release"]
    elif base == "latest-release":
        tags = _git(dest, "tag", "--list", "--sort=-v:refname").stdout.split()
        base = next(t for t in tags if re.fullmatch(r"\d+\.\d+\.\d+", t))
    local = _git(dest, "rev-parse", "--verify", "-q", f"refs/tags/{base}^{{commit}}", check=False)
    if local.returncode == 0:
        return local.stdout.strip(), base
    _git(dest, "fetch", "-q", "--no-tags", _url(upstream), base)
    return _rev(dest, "FETCH_HEAD"), base


def _apply(dest, current, fix):
    """Applies a pull request, returns the new commit and its description."""
    name = f"{fix['repo']}#{fix['pr']}"
    ref = f"refs/testbed/{fix['repo']}/{fix['pr']}"
    _git(dest, "fetch", "-q", "--no-tags", _url(fix["repo"]), f"+refs/pull/{fix['pr']}/head:{ref}")
    head = _rev(dest, ref)
    merge_base = _git(dest, "merge-base", "refs/remotes/origin/main", head, check=False)
    if merge_base.returncode:
        raise Error(f"{name} has no common history with the upstream main")
    proc = _git(
        dest,
        "merge-tree",
        "--write-tree",
        "--name-only",
        f"--merge-base={merge_base.stdout.strip()}",
        current,
        head,
        check=False,
    )
    if proc.returncode == 1:
        lines = proc.stdout.splitlines()
        files = lines[1 : lines.index("")] if "" in lines else lines[1:]
        raise Error(
            f"fix {fix['id']} ({name} @ {head[:10]}) conflicts with"
            f" {current[:10]} in:\n" + "\n".join(f"  {f}" for f in files)
        )
    if proc.returncode:
        raise Error(f"git merge-tree failed for {name}:\n{proc.stderr.strip()}")
    tree = proc.stdout.split()[0]
    info = {"id": fix["id"], "repo": fix["repo"], "pr": fix["pr"], "head": head}
    if tree == _git(dest, "rev-parse", f"{current}^{{tree}}").stdout.strip():
        return current, info | {"applied": False}
    message = f"Apply {name} @ {head[:10]}: {fix['title']}"
    commit = _git(dest, "commit-tree", tree, "-p", current, "-m", message).stdout.strip()
    return commit, info | {"applied": True}


def prepare(base="main", fixes=(), dest=DEST, log=sys.stderr):
    """Checks out the base with the fixes applied.

    Args:
        base: see the module documentation.
        fixes: the entries of `fixes.json` to apply, in order.
        dest: the directory of the checkout.
        log: where the progress is printed.

    Returns:
        a dict with the `path`, the `base` and its commit `base_sha`, the
        checked out `commit` and for each of the `fixes` its `head` and
        whether it was `applied` or already in the base.
    """
    upstream = fixes_lib.load()["upstream"]
    dest.mkdir(parents=True, exist_ok=True)
    if not (dest / ".git").exists():
        _git(dest, "init", "-q")
        _git(dest, "remote", "add", "origin", _url(upstream))
    # The history is needed for the merge bases, the tags for the releases.
    _git(dest, "fetch", "-q", "--tags", "origin", "+refs/heads/main:refs/remotes/origin/main")

    base_sha, base_name = _resolve_base(dest, upstream, base)
    print(f"rules_python: base {base_name} @ {base_sha[:10]}", file=log, flush=True)
    commit = base_sha
    applied = []
    for fix in fixes:
        commit, info = _apply(dest, commit, fix)
        applied.append(info)
        print(
            "rules_python: {} {}#{} @ {}".format(
                "applied" if info["applied"] else "already in the base:",
                fix["repo"],
                fix["pr"],
                info["head"][:10],
            ),
            file=log,
            flush=True,
        )
    _git(dest, "checkout", "-q", "-f", "--detach", commit)
    _git(dest, "clean", "-q", "-fd")
    state = {
        "path": str(dest),
        "base": base_name,
        "base_sha": base_sha,
        "commit": commit,
        "fixes": applied,
    }
    (dest.parent / "state.json").write_text(json.dumps(state, indent=1) + "\n")
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="main", help="the base ref, default: main")
    parser.add_argument(
        "--fix", action="append", default=[], metavar="ID", help="see fixes.json"
    )
    parser.add_argument("--all-fixes", action="store_true", help="apply all of them")
    args = parser.parse_args()
    fixes = fixes_lib.select(fixes_lib.load(), args.fix, args.all_fixes)
    try:
        state = prepare(args.base, fixes)
    except Error as e:
        sys.exit(f"error: {e}")
    print(state["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
