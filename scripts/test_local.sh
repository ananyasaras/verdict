#!/usr/bin/env bash
# Build the judge image and run unit + verdict + escape tests (all local Docker, --network none).
set -euo pipefail
cd "$(dirname "$0")/.."
docker build -q -t verdict-judge:dev -f judge/Dockerfile . >/dev/null
.venv/bin/pytest -q "$@"
