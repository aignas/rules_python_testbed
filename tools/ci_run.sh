#!/usr/bin/env bash
# Run one harness in CI against the release or a rules_python checkout.
#
# The parity differences are the findings of the testbed and they are in the
# job summary, so they do not fail the job: only a harness error does.
set -uo pipefail

harness="$1"
label="$2"
rules_python="$3"

args=(--ci --shutdown --label "$label" "$harness")
if [[ "$label" != "release" ]]; then
  args=(--rules-python "$rules_python" "${args[@]}")
fi

cd "$(dirname "${BASH_SOURCE[0]}")/.."
./run_all.sh "${args[@]}"

python3 tools/report.py --check "$harness" "$label"
