"""Print the harness names as a JSON list for the GitHub Actions matrix."""

import json

import manifest as manifest_lib


def main():
    repos = manifest_lib.select(manifest_lib.load(), [])
    print(json.dumps([r["name"] for r in repos]))


if __name__ == "__main__":
    main()
