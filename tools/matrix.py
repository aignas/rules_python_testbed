"""Print the harness names as a JSON list for the GitHub Actions matrix."""

import json
import sys

import manifest as manifest_lib


def main():
    # The names are optional and may be in one argument, separated by spaces.
    names = " ".join(sys.argv[1:]).split()
    repos = manifest_lib.select(manifest_lib.load(), names)
    print(json.dumps([r["name"] for r in repos]))


if __name__ == "__main__":
    main()
