"""Compare what uv installs with what rules_python depends on, for a harness.

For every scenario (a selection of workspace members, extras and dependency
groups) and every environment (target platform and Python version):

* expected: `uv export --frozen` evaluated for the environment, and the
  dependency edges from walking the lock file, see `uvlock.py`.
* actual: the tagged distributions in the dependency closure of the hub
  targets that the selection depends on directly, see `bazel_side.py`.

The differences are reported per scenario and environment as:

* `missing`: uv installs the distribution, rules_python does not depend on it.
* `extra`: rules_python depends on a distribution that uv does not install.
* `version`: both have the distribution, but in different versions.
* `missing_edges`/`extra_edges`: both have the two distributions, but only
  one side has the dependency edge between them.
* `analysis_failures`: the hub targets that Bazel could not analyze.

rules_python gives a distribution all of the extras that the lock file records
for it, no matter how it is reached. The `extra` and `extra_edges` that this
explains are reported separately as `extras_union`, so that they do not hide
the other differences: such a result has the status `extras-union`.
"""

import argparse
import pathlib
import sys

from packaging.utils import canonicalize_name

import bazel_side
import envs
import manifest as manifest_lib
import uvlock

ROOT = manifest_lib.ROOT


def _name(dist):
    return dist.partition("==")[0]


def _by_name(dists):
    result = {}
    for dist in dists:
        result.setdefault(_name(dist), set()).add(dist.partition("==")[2])
    return result


def compare(expected, expected_edges, union, union_edges, actual_edges):
    """Compares the expected and the actual graphs of one environment.

    Args:
        expected: the set of `name==version` that uv installs.
        expected_edges: `dist id -> set of dist ids` from the lock file.
        union: the same as `expected` in the all extras model.
        union_edges: the same as `expected_edges` in the all extras model.
        actual_edges: `dist id -> set of dist ids` from Bazel.

    Returns:
        a dict of the non-empty difference lists.
    """
    actual = set(actual_edges)
    diff = {
        "missing": [],
        "extra": [],
        "version": [],
        "missing_edges": [],
        "extra_edges": [],
        "extras_union": [],
    }

    want = _by_name(expected)
    have = _by_name(actual)
    for name in sorted(set(want) | set(have)):
        if name not in have:
            diff["missing"] += [f"{name}=={v}" for v in sorted(want[name])]
        elif name not in want:
            for version in sorted(have[name]):
                dist = f"{name}=={version}"
                diff["extras_union" if dist in union else "extra"].append(dist)
        elif want[name] != have[name]:
            diff["version"].append(
                "{}: uv {} != rules_python {}".format(
                    name,
                    ",".join(sorted(want[name])),
                    ",".join(sorted(have[name])),
                )
            )

    for dist in sorted(expected & actual):
        want_deps = {_name(d) for d in expected_edges.get(dist, ())}
        have_deps = {_name(d) for d in actual_edges.get(dist, ())}
        union_deps = {_name(d) for d in union_edges.get(dist, ())}
        for dep in sorted(want_deps - have_deps):
            diff["missing_edges"].append(f"{dist} -> {dep}")
        for dep in sorted(have_deps - want_deps):
            key = "extras_union" if dep in union_deps else "extra_edges"
            diff[key].append(f"{dist} -> {dep}")

    return {k: v for k, v in diff.items() if v}


def _status(diff):
    if "harness_error" in diff:
        return "harness-error"
    if "analysis_failures" in diff:
        return "analysis-failure"
    if set(diff) - {"extras_union"}:
        return "diff"
    if diff:
        return "extras-union"
    return "pass"


def _variants(lock, selection):
    """The `_variants` flag value of the hub for the `conflicts` items.

    rules_python and rules_pycross name the items `extra_<project>_<extra>`,
    `group_<project>_<group>` and `package_<project>`.

    Returns:
        the comma separated flag names, empty if no item is enabled.
    """
    declared = set()
    for conflict_set in lock.conflicts:
        for item in conflict_set:
            pkg = canonicalize_name(item["package"])
            if "extra" in item:
                declared.add(f"extra-{len(pkg)}-{pkg}-{canonicalize_name(item['extra'])}")
            elif "group" in item:
                declared.add(f"group-{len(pkg)}-{pkg}-{canonicalize_name(item['group'])}")
    names = []
    for token in sorted(lock.conflict_items(selection) & declared):
        kind, length, rest = token.split("-", 2)
        pkg, name = rest[: int(length)], rest[int(length) + 1 :]
        names.append(f"{kind}_{pkg}_{name}")
    return ",".join(names)


def run(repo, bazel_flags, include_ci_only=False, bazel=True, only=None):
    """Runs all of the scenarios of a harness.

    Args:
        repo: the manifest entry of the harness.
        bazel_flags: extra flags for Bazel, e.g. the rules_python override.
        include_ci_only: also run the scenarios marked `ci_only`.
        bazel: False to only check the uv side.
        only: an optional dict of the `scenarios`, `platforms` and `pythons`
            to run, a list of names each; a selected scenario is run even
            if it is `ci_only`.

    Returns:
        the list of the results, a dict per scenario and environment.
    """
    checkout = ROOT / "checkouts" / repo["name"]
    project_dir = checkout / repo.get("project_dir", ".")
    lock = uvlock.Lock(project_dir / "uv.lock")
    hub = repo.get("hub", "pypi")

    # (platform, python) -> [(scenario name, selection)]
    only = {k: v for k, v in (only or {}).items() if v}
    known = {s["name"] for s in repo["scenarios"]}
    unknown = sorted(set(only.get("scenarios", ())) - known)
    if unknown:
        raise ValueError(
            f"unknown scenario(s) {', '.join(unknown)}, known: {', '.join(sorted(known))}"
        )
    by_env = {}
    for scenario in repo["scenarios"]:
        if "scenarios" in only:
            if scenario["name"] not in only["scenarios"]:
                continue
        elif scenario.get("ci_only") and not include_ci_only:
            continue
        selection = uvlock.Selection.from_json(scenario)
        for platform in scenario.get("platforms", repo["platforms"]):
            if platform not in only.get("platforms", [platform]):
                continue
            for python in scenario.get("pythons", repo["pythons"]):
                if python not in only.get("pythons", [python]):
                    continue
                by_env.setdefault((platform, python), []).append(
                    (scenario["name"], selection)
                )

    exports = {}
    pending = []
    all_roots = set()
    for (platform, python), scenarios in by_env.items():
        env = envs.marker_env(platform, repo["pythons"][python])
        for name, selection in scenarios:
            if name not in exports:
                exports[name] = uvlock.export(project_dir, selection)
            expected = uvlock.export_dists(lock, exports[name], env)
            graph = lock.walk(selection, env)
            union = lock.walk(selection, env, union_extras=True)
            item = {
                "scenario": name,
                "platform": platform,
                "python": python,
                "expected": expected,
                "graph": graph,
                "union": union,
                "roots": graph.roots(),
                # The conflict items are selected with the flags of the hub.
                "variants": _variants(lock, selection),
            }
            if graph.dists() != expected:
                item["harness_error"] = (
                    "the lock walk and uv export disagree: only uv {}, only walk {}"
                ).format(
                    sorted(expected - graph.dists()), sorted(graph.dists() - expected)
                )
            all_roots |= {_name(r) for r in item["roots"]}
            pending.append(item)

    if bazel:
        bazel_side.write_build_file(checkout, hub, all_roots)

    results = []
    builds = {}
    for item in pending:
        result = {k: item[k] for k in ("scenario", "platform", "python")}
        result["expected_count"] = len(item["expected"])
        diff = {}
        if "harness_error" in item:
            diff["harness_error"] = item["harness_error"]
        elif bazel:
            key = (item["platform"], item["python"], item["variants"])
            if key not in builds:
                roots = set()
                for other in pending:
                    if (other["platform"], other["python"], other["variants"]) == key:
                        roots |= {_name(r) for r in other["roots"]}
                flags = list(bazel_flags)
                if key[2]:
                    flags.append(f"--@{hub}//_variants={key[2]}")
                print(
                    f"[{repo['name']}] bazel build: {key[0]} py{key[1]},"
                    f" {len(roots)} hub targets"
                    + (f", _variants={key[2]}" if key[2] else ""),
                    file=sys.stderr,
                    flush=True,
                )
                builds[key] = bazel_side.build(
                    checkout, roots, key[0], repo["pythons"][key[1]], flags
                )
            build = builds[key]
            actual_edges, failed = build.closure(_name(r) for r in item["roots"])
            result["actual_count"] = len(actual_edges)
            diff = compare(
                item["expected"],
                item["graph"].edges(),
                item["union"].dists(),
                item["union"].edges(),
                actual_edges,
            )
            if failed:
                # The closure is incomplete, so the other kinds would only
                # repeat that the targets are missing.
                diff = {"analysis_failures": failed}
                result["errors"] = build.errors()
        result["status"] = _status(diff) if (bazel or diff) else "not-run"
        result["diff"] = diff
        results.append(result)
    return results


def summarize(results):
    """Returns the counts of the results by status."""
    counts = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    return counts


def print_results(name, results, verbose_limit=8):
    for result in results:
        diff = result["diff"]
        counts = ", ".join(f"{k}={len(v)}" for k, v in diff.items())
        print(
            "{:16s} {:28s} {:15s} py{:5s} uv={:<4d} rules_python={:<4} {}".format(
                result["status"],
                result["scenario"],
                result["platform"],
                result["python"],
                result["expected_count"],
                result.get("actual_count", "-"),
                counts,
            )
        )
        for kind, items in diff.items():
            if kind == "extras_union":
                continue
            if isinstance(items, str):
                items = [items]
            for item in items[:verbose_limit]:
                print(f"    {kind}: {item}")
            if len(items) > verbose_limit:
                print(f"    {kind}: ... {len(items) - verbose_limit} more")
        for error in result.get("errors", [])[:verbose_limit]:
            print(f"    {error[:400]}")
    print(f"[{name}] {summarize(results)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("name", help="the harness to run")
    parser.add_argument(
        "--rules-python", help="a local rules_python checkout to use instead"
    )
    parser.add_argument(
        "--ci", action="store_true", help="also run the scenarios marked ci_only"
    )
    parser.add_argument(
        "--no-bazel", action="store_true", help="only check the uv side"
    )
    args = parser.parse_args()

    [repo] = manifest_lib.select(manifest_lib.load(), [args.name])
    flags = []
    if args.rules_python:
        path = pathlib.Path(args.rules_python).resolve()
        flags.append(f"--override_module=rules_python={path}")

    results = run(repo, flags, include_ci_only=args.ci, bazel=not args.no_bazel)
    print_results(repo["name"], results)
    bad = set(summarize(results)) - {"pass", "extras-union", "not-run"}
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
