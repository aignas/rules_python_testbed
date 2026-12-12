"""Helpers to read manifest.json."""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load():
    return json.loads((ROOT / "manifest.json").read_text())


def select(manifest, names, include_all=False):
    """Returns the manifest entries for the names, or the enabled ones."""
    by_name = {r["name"]: r for r in manifest["repos"]}
    if names:
        missing = [n for n in names if n not in by_name]
        if missing:
            sys.exit(f"error: unknown harness(es): {', '.join(missing)}")
        return [by_name[n] for n in names]
    if include_all:
        return manifest["repos"]
    return [r for r in manifest["repos"] if r.get("status", "enabled") == "enabled"]


def print_list(manifest):
    for r in manifest["repos"]:
        pythons = ",".join(r["pythons"])
        print(
            f"{r['name']:26s} {r.get('status', 'enabled'):9s} py{pythons:10s}"
            f" {len(r['scenarios'])} scenarios {r['url']} @ {r['commit'][:10]}"
        )
