"""Verify that the pull requests of fixes.json change the results as declared.

For every entry and every harness that it declares something about, the
scenarios are run twice: with rules_python at the base ref, and with the pull
request applied on top of it, see `rules_python_checkout.py`. Then, for every
scenario and environment:

* A result with a declared change must be `from` before and `to` after.
* A result declared as `unchanged`, which is all that the `partial` and the
  `related` entries may declare, must not get worse.
* Any other result must keep its status, and must not be worse than the one
  recorded in `baselines/<harness>/`.
* If the result with the pull request is recorded in
  `baselines/fixes/<id>/<harness>.json`, it must be the same, also in the
  details of the diff. `--update` records it.

A pull request that is not in fixes.json has nothing declared, so only a
result that gets worse is an error and the other changes are listed.

A table is printed and the exit code is 1 if anything is not as declared.
"""

import argparse
import json
import pathlib
import subprocess
import sys

import fixes as fixes_lib
import manifest as manifest_lib
import report
import rules_python_checkout

ROOT = manifest_lib.ROOT

_RANK = {status: i for i, status in enumerate(fixes_lib.STATUSES)}


def _results_path(harness, label):
    return ROOT / "results" / harness / f"{label}.json"


def _recorded_path(fix, harness):
    return ROOT / "baselines" / "fixes" / fix["id"] / f"{harness}.json"


def _run(args, harness, scenarios, label, path):
    """Runs the scenarios of a harness, returns the list of the results."""
    output = _results_path(harness, label)
    if not args.no_run:
        output.unlink(missing_ok=True)
        cmd = [sys.executable, str(ROOT / "tools" / "run_all.py")]
        cmd += ["--rules-python", path, "--label", label, "--ci", "--shutdown"]
        for scenario in scenarios or []:
            cmd += ["--scenario", scenario]
        for platform in args.platform:
            cmd += ["--platform", platform]
        for python in args.python:
            cmd += ["--python", python]
        # The exit code only says whether there are differences.
        subprocess.run(cmd + [harness], check=False)
    if not output.is_file():
        sys.exit(f"error: no results in {output.relative_to(ROOT)}")
    return json.loads(output.read_text())


def _filtered(args, expect):
    """Whether a declared expectation is outside of what was asked to run."""
    return any(
        selected and expect.get(key, "*") not in ["*", *selected]
        for key, selected in (
            ("scenario", args.scenario),
            ("platform", args.platform),
            ("python", args.python),
        )
    )


def _verdict(fix, expect, before, after, baseline, recorded, current):
    """Returns `(expected, problem)` for one result, the problem may be None."""
    problem = None
    worse = _RANK[after["status"]] < max(
        _RANK[before["status"]], _RANK.get(baseline, 0)
    )
    if expect and expect["to"] != fixes_lib.UNCHANGED:
        expected = f"{expect['from']} → {expect['to']}"
        if before["status"] != expect["from"]:
            problem = f"is {before['status']} without the fix"
        elif after["status"] != expect["to"]:
            problem = f"is {after['status']} with the fix"
    elif expect:
        expected = "no regression"
        if expect.get("from") and before["status"] != expect["from"]:
            problem = f"is {before['status']} without it"
        elif worse:
            problem = "regression"
    else:
        expected = "no regression" if fix.get("ad_hoc") else "no change"
        if after["status"] == "harness-error":
            problem = "harness error"
        elif worse:
            problem = "regression"
        elif before["status"] != after["status"] and not fix.get("ad_hoc"):
            problem = "not declared in fixes.json"
    if not problem and recorded is not None and recorded != current:
        problem = "differs from the recorded result"
    return expected, problem


def verify(args, fix, harness, base_runs):
    """Runs one harness for one entry, returns the rows of the table."""
    scenarios = args.scenario or fixes_lib.scenarios(fix, harness)
    key = (harness, tuple(scenarios or ()))
    if key not in base_runs:
        state = rules_python_checkout.prepare(args.base)
        base_runs[key] = (
            state,
            _run(args, harness, scenarios, f"fix-{fix['id']}-before", state["path"]),
        )
    base_state, before = base_runs[key]

    state = rules_python_checkout.prepare(args.base, [fix])
    in_base = not state["fixes"][0]["applied"]
    if in_base:
        after = before
    else:
        after = _run(args, harness, scenarios, f"fix-{fix['id']}-after", state["path"])

    release = manifest_lib.load()["rules_python_baselines"]["release"]
    label = {"main": "main", release: "release"}.get(base_state["base"])
    baseline = report._load(ROOT / "baselines" / harness / f"{label}.json") or {}
    recorded = {}
    if base_state["base"] == "main" and not args.update:
        recorded = report._load(_recorded_path(fix, harness)) or {}
    before_by_key = {report._key(r): r for r in before}
    compact = report._compact(after)

    rows = []
    seen = set()
    for result in after:
        name = report._key(result)
        expect = fixes_lib.expectation(fix, harness, result)
        if expect:
            seen.add(id(expect))
        if in_base and expect and expect["to"] != fixes_lib.UNCHANGED:
            # The pull request is merged: the base has the fixed result.
            expected = f"{expect['to']} (in the base)"
            problem = None
            if result["status"] != expect["to"]:
                problem = f"is {result['status']} in the base"
        elif name not in before_by_key:
            expected, problem = "-", "no result without the fix"
        else:
            expected, problem = _verdict(
                fix,
                expect,
                before_by_key[name],
                result,
                baseline.get(name, {}).get("status"),
                recorded.get(name),
                compact.get(name),
            )
            if problem == "differs from the recorded result":
                problem += f" ({_recorded_path(fix, harness).relative_to(ROOT)})"
        rows.append(
            {
                "fix": fix["id"],
                "harness": harness,
                "result": name,
                "before": before_by_key.get(name, {}).get("status", "-"),
                "after": result["status"],
                "expected": expected,
                "problem": problem,
            }
        )
    for expect in fix.get("expect", []):
        if expect["harness"] == harness and id(expect) not in seen:
            if _filtered(args, expect):
                continue
            rows.append(
                {
                    "fix": fix["id"],
                    "harness": harness,
                    "result": fixes_lib.describe(expect).replace("`", ""),
                    "before": "-",
                    "after": "-",
                    "expected": "-",
                    "problem": "no result matches the declaration",
                }
            )

    if args.update:
        path = _recorded_path(fix, harness)
        path.parent.mkdir(parents=True, exist_ok=True)
        merged = (report._load(path) or {}) | compact
        path.write_text(json.dumps(merged, indent=1, sort_keys=True) + "\n")
    return state, rows


def _table(rows, markdown=False):
    header = ["fix", "harness", "scenario/platform/python", "before", "after"]
    header += ["expected", "verdict"]
    cells = [
        [
            r["fix"],
            r["harness"],
            r["result"],
            r["before"],
            r["after"],
            r["expected"],
            f"FAIL: {r['problem']}" if r["problem"] else "ok",
        ]
        for r in rows
    ]
    if markdown:
        lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        lines += ["| " + " | ".join(row) + " |" for row in cells]
        return "\n".join(lines)
    widths = [max(len(row[i]) for row in [header] + cells) for i in range(len(header))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
        for row in [header] + cells
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--fix",
        action="append",
        default=[],
        metavar="ID",
        help="an id of fixes.json, the number of an upstream pull request or"
        " <owner>/<repo>#<number>; default: all of fixes.json",
    )
    parser.add_argument("--base", default="main", help="the base ref, default: main")
    parser.add_argument(
        "--harness",
        action="append",
        default=[],
        help="only these harnesses; needed for a pull request that is not in"
        " fixes.json",
    )
    parser.add_argument("--scenario", action="append", default=[])
    parser.add_argument("--platform", action="append", default=[])
    parser.add_argument("--python", action="append", default=[])
    parser.add_argument(
        "--no-run",
        action="store_true",
        help="compare the results/<harness>/fix-<id>-{before,after}.json of an"
        " earlier run, e.g. the ones downloaded from CI",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="record the results in baselines/fixes/<id>/<harness>.json",
    )
    parser.add_argument("--markdown", metavar="FILE", help="append the table to FILE")
    args = parser.parse_args()
    args.harness = " ".join(args.harness).split()

    data = fixes_lib.load()
    fixes = fixes_lib.select(data, args.fix) if args.fix else data["fixes"]
    known = {r["name"] for r in manifest_lib.load()["repos"]}
    rows = []
    notes = []
    base_runs = {}
    try:
        for fix in fixes:
            harnesses = fixes_lib.harnesses(fix)
            if args.harness:
                harnesses = [
                    h for h in args.harness if fix.get("ad_hoc") or h in harnesses
                ]
            if fix.get("ad_hoc") and not harnesses:
                sys.exit(f"error: {fix['id']} is not in fixes.json, pass --harness")
            for harness in harnesses:
                if harness not in known:
                    sys.exit(f"error: unknown harness {harness}")
                state, fix_rows = verify(args, fix, harness, base_runs)
                rows += fix_rows
                info = state["fixes"][0]
                note = "{}: {}#{} @ {} on {} @ {}".format(
                    fix["id"],
                    fix["repo"],
                    fix["pr"],
                    info["head"][:10],
                    state["base"],
                    state["base_sha"][:10],
                )
                if not info["applied"]:
                    note += ", already in the base: update the status in fixes.json"
                if note not in notes:
                    notes.append(note)
    except rules_python_checkout.Error as e:
        sys.exit(f"error: {e}")

    failed = [r for r in rows if r["problem"]]
    print("\n=== fixes ===")
    print("\n".join(notes))
    print()
    print(_table(rows) if rows else "nothing to verify")
    print(f"\n{len(rows) - len(failed)} ok, {len(failed)} failed")
    if args.markdown:
        with pathlib.Path(args.markdown).open("a") as f:
            f.write("### Fixes\n\n" + "\n".join(f"- {n}" for n in notes) + "\n\n")
            f.write(_table(rows, markdown=True) + "\n")
    return 1 if failed or not rows else 0


if __name__ == "__main__":
    sys.exit(main())
