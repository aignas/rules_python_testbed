"""Run the parity check of the harnesses and print a summary."""

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

import fixes as fixes_lib
import manifest as manifest_lib
import parity
import rules_python_checkout

ROOT = manifest_lib.ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="harnesses, default: all enabled")
    parser.add_argument("--all", action="store_true", help="include disabled ones")
    parser.add_argument(
        "--rules-python",
        metavar="PATH",
        help="use a local rules_python checkout or worktree via --override_module,"
        " without editing the MODULE.bazel files",
    )
    parser.add_argument(
        "--base",
        metavar="REF",
        help="use bazel-contrib/rules_python at this ref: `main`, `release`,"
        " `latest-release`, a branch, a tag or a commit; default with --fix: main",
    )
    parser.add_argument(
        "--fix",
        action="append",
        default=[],
        metavar="ID",
        help="apply a pull request on top of the base: an id of fixes.json, the"
        " number of an upstream pull request or <owner>/<repo>#<number>;"
        " may be repeated",
    )
    parser.add_argument(
        "--all-fixes",
        action="store_true",
        help="apply all of the entries of fixes.json of the kind `fix`",
    )
    parser.add_argument(
        "--scenario",
        action="append",
        default=[],
        help="only run this scenario, also if it is ci_only; may be repeated",
    )
    parser.add_argument(
        "--platform", action="append", default=[], help="only run this platform"
    )
    parser.add_argument(
        "--python", action="append", default=[], help="only run this Python version"
    )
    parser.add_argument(
        "--nocache",
        action="store_true",
        help="run `bazel clean` first, so that nothing is taken from an earlier run",
    )
    parser.add_argument(
        "--ci", action="store_true", help="also run the scenarios marked ci_only"
    )
    parser.add_argument(
        "--no-bazel", action="store_true", help="only check the uv side"
    )
    parser.add_argument("--no-setup", action="store_true", help="skip ./setup.sh")
    parser.add_argument(
        "--shutdown", action="store_true", help="`bazel shutdown` after each harness"
    )
    parser.add_argument(
        "--label",
        help="the name of the results file, default: `local` with --rules-python,"
        " the base and the fixes with --base or --fix, e.g. `main+4637`,"
        " otherwise `release`",
    )
    parser.add_argument("--list", action="store_true", help="list the harnesses")
    args = parser.parse_args()

    manifest = manifest_lib.load()
    if args.list:
        manifest_lib.print_list(manifest)
        return 0
    repos = manifest_lib.select(manifest, args.names, args.all)
    if not args.no_setup:
        subprocess.run(
            [sys.executable, str(ROOT / "tools" / "setup.py"), "--all"]
            + [r["name"] for r in repos],
            check=True,
        )

    label = args.label or ("local" if args.rules_python else "release")
    if args.base or args.fix or args.all_fixes:
        if args.rules_python:
            parser.error("--rules-python cannot be combined with --base or --fix")
        fixes = fixes_lib.select(fixes_lib.load(), args.fix, args.all_fixes)
        if not args.no_bazel:
            try:
                state = rules_python_checkout.prepare(args.base or "main", fixes)
            except rules_python_checkout.Error as e:
                sys.exit(f"error: {e}")
            args.rules_python = state["path"]
        label = args.label or "+".join(
            [(args.base or "main").replace("/", "-")] + [f["id"] for f in fixes]
        )

    flags = []
    if args.rules_python:
        path = pathlib.Path(args.rules_python).resolve()
        flags.append(f"--override_module=rules_python={path}")
    bazel = os.environ.get("BAZEL", "bazel")

    summary = []
    for repo in repos:
        checkout = ROOT / "checkouts" / repo["name"]
        print(f"\n=== {repo['name']} ({label}) ===", flush=True)
        start = time.monotonic()
        if args.nocache and not args.no_bazel:
            subprocess.run([bazel, "clean"], cwd=checkout, check=False)
        try:
            results = parity.run(
                repo,
                flags,
                include_ci_only=args.ci,
                bazel=not args.no_bazel,
                only={
                    "scenarios": args.scenario,
                    "platforms": args.platform,
                    "pythons": args.python,
                },
            )
        except (RuntimeError, ValueError) as e:
            print(f"error: {e}")
            results = [
                {
                    "scenario": "*",
                    "platform": "*",
                    "python": "*",
                    "expected_count": 0,
                    "status": "harness-error",
                    "diff": {"harness_error": str(e)},
                }
            ]
        if args.shutdown and not args.no_bazel:
            subprocess.run([bazel, "shutdown"], cwd=checkout, check=False)
        parity.print_results(repo["name"], results)
        output = ROOT / "results" / repo["name"] / f"{label}.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(results, indent=1, sort_keys=True) + "\n")
        summary.append(
            (repo["name"], parity.summarize(results), time.monotonic() - start)
        )

    print("\n=== summary ===")
    failed = False
    for name, counts, elapsed in summary:
        text = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
        print(f"{name:26s} {elapsed:6.0f}s  {text}")
        failed = failed or bool(set(counts) - {"pass", "extras-union", "not-run"})
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
