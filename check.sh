#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

python_bin=${LANPULSE_PYTHON:-python3}
if ! "$python_bin" -c 'import tomllib' 2>/dev/null; then
  python_bin=$(uv python find '>=3.11')
fi
if command -v ruff >/dev/null; then
  lint=(ruff)
else
  lint=(uvx ruff==0.17.6)
fi
"${lint[@]}" check .
"${lint[@]}" format --check .
LANPULSE_CONFIG=/dev/null "$python_bin" -m unittest discover -q
pnpm --dir web lint
pnpm --dir web build
