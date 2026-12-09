#!/usr/bin/env bash
# One command for every check: format, lint, types, tests, vulnerability audit.
#   ./check.sh            local .venv
#   ./check.sh --py315    also run the tests in python:3.15-slim (the agent image's Python)
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || PY=.venv/Scripts/python
SRC="agent tests eval/harness.py eval/bakeoff.py eval/make_split.py"
$PY -m ruff format --check $SRC
$PY -m ruff check $SRC
$PY -m mypy
$PY -m pytest -q
$PY -m pip_audit -r requirements-dev.txt
if [ "${1:-}" = "--py315" ]; then
  HOST_DIR="$(pwd -W 2>/dev/null || pwd)"  # Git Bash on Windows needs a C:/... path
  MSYS_NO_PATHCONV=1 docker run --rm -v "$HOST_DIR":/src -w /src python:3.15-slim sh -c \
    "pip install -q --no-cache-dir --root-user-action=ignore -r requirements-dev.txt && python -m pytest -q -m 'not integration' -p no:cacheprovider"
fi
