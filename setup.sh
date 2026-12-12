#!/usr/bin/env bash
# Fetch the pinned upstream checkouts and overlay the harness files.
# See tools/setup.py for the options.
set -euo pipefail

exec python3 "$(dirname "${BASH_SOURCE[0]}")/tools/setup.py" "$@"
