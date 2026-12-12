"""Print the results of a harness as Markdown and compare them to the baseline.

The results of `run_all.sh` are in `results/<harness>/<label>.json`. The
recorded results of the `release` and `main` baselines of rules_python are in
`baselines/<harness>/<label>.json`: with `--check` a result that differs from
the recorded one is an error, so that both the regressions and the fixes in
rules_python are noticed. Use `--update` to record the current results.
"""

import argparse
import json
import sys

import manifest as manifest_lib

ROOT = manifest_lib.ROOT

_KINDS = [
    "missing",
    "extra",
    "version",
    "missing_edges",
    "extra_edges",
    "analysis_failures",
    "harness_error",
    "extras_union",
]


def _key(result):
    return f"{result['scenario']}/{result['platform']}/py{result['python']}"


def _compact(results):
    """The part of the results that is compared with the baseline."""
    return {
        _key(r): {"status": r["status"], "diff": r["diff"]}
        for r in results
        if r["status"] != "not-run"
    }


def _load(path):
    return json.loads(path.read_text()) if path.is_file() else None


def markdown(name, label, results):
    lines = [f"### {name} ({label})", ""]
    lines.append("| scenario | platform | python | uv | rules_python | status | diff |")
    lines.append("|---|---|---|---:|---:|---|---|")
    for r in results:
        counts = ", ".join(
            f"{kind}: {len(r['diff'][kind]) if isinstance(r['diff'][kind], list) else 1}"
            for kind in _KINDS
            if kind in r["diff"]
        )
        lines.append(
            "| {} | {} | {} | {} | {} | {} | {} |".format(
                r["scenario"],
                r["platform"],
                r["python"],
                r["expected_count"],
                r.get("actual_count", "-"),
                r["status"],
                counts,
            )
        )
    details = {}
    for r in results:
        for kind in _KINDS[:-1]:
            items = r["diff"].get(kind, [])
            for item in [items] if isinstance(items, str) else items:
                details.setdefault(f"{kind}: {item}", []).append(_key(r))
        for error in r.get("errors", []):
            details.setdefault(f"error: {error[:500]}", []).append(_key(r))
    if details:
        lines += ["", "<details><summary>Differences</summary>", ""]
        for item, keys in sorted(details.items()):
            where = ", ".join(keys[:3]) + (f" (+{len(keys) - 3})" if len(keys) > 3 else "")
            lines.append(f"- `{item}` in {where}")
        lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def check(name, label, results):
    """Returns the list of the differences from the recorded baseline."""
    problems = [
        f"{_key(r)}: {r['diff'].get('harness_error', r['status'])}"
        for r in results
        if r["status"] == "harness-error"
    ]
    baseline = _load(ROOT / "baselines" / name / f"{label}.json")
    if baseline is None:
        return problems
    for key, current in sorted(_compact(results).items()):
        if key in baseline and baseline[key] != current:
            problems.append(
                f"{key}: {current['status']} differs from the baseline"
                f" ({baseline[key]['status']})"
            )
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="the harness")
    parser.add_argument("label", help="the results label, e.g. release or main")
    parser.add_argument("--check", action="store_true", help="compare to the baseline")
    parser.add_argument("--update", action="store_true", help="record the baseline")
    args = parser.parse_args()

    results = _load(ROOT / "results" / args.name / f"{args.label}.json")
    if results is None:
        sys.exit(f"error: no results for {args.name} ({args.label})")

    if args.update:
        path = ROOT / "baselines" / args.name / f"{args.label}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        recorded = (_load(path) or {}) | _compact(results)
        path.write_text(json.dumps(recorded, indent=1, sort_keys=True) + "\n")
        return 0
    if args.check:
        problems = check(args.name, args.label, results)
        for problem in problems:
            print(f"error: {problem}")
        return 1 if problems else 0
    print(markdown(args.name, args.label, results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
