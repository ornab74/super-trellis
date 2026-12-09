#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
command -v python3 >/dev/null || { echo 'Install Python 3 to start the terminal interface.' >&2; exit 2; }
exec python3 scripts/trellis_tui.py "$@"
