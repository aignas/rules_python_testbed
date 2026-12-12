"""Fetch the pinned upstream commits and overlay the harness files.

Nothing from the upstream projects is stored in this repository: a checkout is
a shallow fetch of the commit pinned in manifest.json into `checkouts/<name>`
plus the files from `common/` and `harnesses/<name>/` copied on top of it.
"""

import argparse
import pathlib
import shutil
import subprocess
import sys

import manifest as manifest_lib

ROOT = manifest_lib.ROOT

# The list of the files that the previous overlay has copied, so that the files
# removed from a harness are also removed from the checkout.
_OVERLAY_RECORD = ".rules_python_testbed_overlay"

# Where the files shared by all of the harnesses go inside a checkout.
_COMMON_DIR = "_parity"


# The files that are checked out, see `git sparse-checkout`.
_SPARSE_PATTERNS = ["uv.lock", "pyproject.toml", ".python-version"]


def _sparse_patterns(repo):
    return _SPARSE_PATTERNS + repo.get("sparse", [])


def _git(checkout, *args):
    subprocess.run(["git", "-C", str(checkout), *args], check=True)


def _fetch(repo, checkout, reset):
    commit = repo["commit"]
    if not (checkout / ".git").exists():
        print(f"[{repo['name']}] fetching {repo['url']} @ {commit[:10]}")
        checkout.mkdir(parents=True, exist_ok=True)
        _git(checkout, "init", "-q")
        _git(checkout, "remote", "add", "origin", repo["url"])
    else:
        head = subprocess.run(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if head == commit and not reset:
            print(f"[{repo['name']}] already at {commit[:10]}")
            return
        print(f"[{repo['name']}] moving to {commit[:10]}")
    # Only the project metadata and the lock files are needed, so skip the
    # blobs of everything else: some of the upstream repositories are huge.
    _git(checkout, "sparse-checkout", "set", "--no-cone", *_sparse_patterns(repo))
    _git(
        checkout, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit
    )
    _git(checkout, "checkout", "-q", "--force", "FETCH_HEAD")


def _overlay(repo, checkout):
    copied = set()
    sources = [(ROOT / "common", pathlib.Path(_COMMON_DIR))]
    sources.append((ROOT / "harnesses" / repo["name"], pathlib.Path(".")))
    for src_dir, dst_prefix in sources:
        for src in sorted(src_dir.rglob("*")):
            if not src.is_file():
                continue
            rel = dst_prefix / src.relative_to(src_dir)
            dst = checkout / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.add(rel.as_posix())

    record = checkout / _OVERLAY_RECORD
    stale = set()
    if record.is_file():
        stale = set(record.read_text().split()) - copied
    for rel in sorted(stale):
        path = checkout / rel
        if path.is_file():
            path.unlink()
    record.write_text("\n".join(sorted(copied)) + "\n")
    print(f"[{repo['name']}] overlaid {len(copied)} file(s), removed {len(stale)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="harnesses, default: all enabled")
    parser.add_argument("--all", action="store_true", help="include disabled ones")
    parser.add_argument(
        "--overlay-only", action="store_true", help="do not fetch, only copy"
    )
    parser.add_argument(
        "--reset", action="store_true", help="force the checkout to the pin"
    )
    parser.add_argument("--list", action="store_true", help="list the harnesses")
    args = parser.parse_args()

    manifest = manifest_lib.load()
    if args.list:
        manifest_lib.print_list(manifest)
        return

    for repo in manifest_lib.select(manifest, args.names, args.all):
        checkout = ROOT / "checkouts" / repo["name"]
        if args.overlay_only:
            if not checkout.is_dir():
                sys.exit(f"error: no checkout for {repo['name']}, run ./setup.sh first")
        else:
            _fetch(repo, checkout, args.reset)
        _overlay(repo, checkout)


if __name__ == "__main__":
    main()
