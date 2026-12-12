#!/usr/bin/env bash
# Verify one fix with one harness in CI, see tools/verify_fixes.py.
set -uo pipefail

fix="$1"
name="$2"
harness="$3"
base="${4:-main}"

cd "$(dirname "${BASH_SOURCE[0]}")/.."
./verify_fixes.sh --fix "$fix" --harness "$harness" --base "$base" \
  --markdown "${GITHUB_STEP_SUMMARY:-/dev/null}"
status=$?

for label in "fix-$name-before" "fix-$name-after"; do
  if [[ -f "results/$harness/$label.json" ]]; then
    python3 tools/report.py "$harness" "$label" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
  fi
done
exit "$status"
