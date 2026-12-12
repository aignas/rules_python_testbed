#!/usr/bin/env bash
# Remove the preinstalled toolchains of the GitHub runner that are not needed.
#
# Every wheel in the closure of a scenario is downloaded and extracted for
# each platform and Python version, which needs more than the default 14 GB.
set -euo pipefail

sudo rm -rf \
  /opt/ghc \
  /opt/hostedtoolcache/CodeQL \
  /usr/local/lib/android \
  /usr/local/share/boost \
  /usr/share/dotnet \
  /usr/share/swift
df -h /
