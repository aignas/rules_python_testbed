#!/usr/bin/env bash
# Fetch a rules_python ref into a directory for `run_all.sh --rules-python`.
set -euo pipefail

ref="$1"
dest="$2"

git init -q "$dest"
git -C "$dest" remote add origin https://github.com/bazel-contrib/rules_python.git
git -C "$dest" fetch -q --depth 1 origin "$ref"
git -C "$dest" checkout -q FETCH_HEAD
git -C "$dest" log -1 --format='rules_python @ %H %s'
