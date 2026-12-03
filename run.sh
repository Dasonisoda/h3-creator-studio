#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
umask 077
if [[ ! -x .venv/bin/python ]]; then
  uv sync --frozen --no-dev
fi
exec .venv/bin/python -m yuzu_agent "$@"
