"""A runtime smoke test for a harness.

The arguments are `name==version` to check that the distribution is installed
in that version, or a module name to import.
"""

import importlib
import importlib.metadata
import sys


def main(args):
    failures = []
    for arg in args:
        name, sep, want = arg.partition("==")
        if not sep:
            importlib.import_module(name)
            continue
        got = importlib.metadata.version(name)
        if got != want:
            failures.append(f"{name}: expected {want}, got {got}")
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
