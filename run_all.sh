#!/usr/bin/env bash
# Run the uv parity check of the harnesses.
# See tools/run_all.py for the options.
set -euo pipefail

exec python3 "$(dirname "${BASH_SOURCE[0]}")/tools/run_all.py" "$@"
