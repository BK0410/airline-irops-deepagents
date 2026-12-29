#!/bin/sh
# Starts the app at http://localhost:8000
cd "$(dirname "$0")" || exit 1
[ -f .env ] || { echo "Copy .env.example to .env and fill it in first."; exit 1; }
[ -d .venv ] || { uv venv --python 3.13 .venv && uv pip install -r requirements.txt; } || exit 1
exec .venv/bin/uvicorn backend.main:app --port "${PORT:-8000}"
