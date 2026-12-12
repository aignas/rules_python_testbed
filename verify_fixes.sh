#!/usr/bin/env bash
# Verify that the pull requests of fixes.json change the results as declared.
# See tools/verify_fixes.py for the options.
set -euo pipefail

exec python3 "$(dirname "${BASH_SOURCE[0]}")/tools/verify_fixes.py" "$@"
