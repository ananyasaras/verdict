#!/usr/bin/env bash
# Start the whole app LOCALLY: DynamoDB Local + ElasticMQ (Docker, 127.0.0.1 only) + the web/API server + judge workers.
# No AWS account, no credentials, no cost. Ctrl-C stops everything this script started (and nothing else).
#
#   scripts/dev_up.sh           normal mode: real accounts (Create account / Sign in), real clock. Data is kept in ~/.verdict-local/app
#   scripts/dev_up.sh --demo    DEMO/TEST mode: preset identities with no password (Alice, Bob, Olga...), simulated contest clock. Data in ~/.verdict-local/demo
# Data survives restarts in both modes. Wiping it is a separate, deliberate step: scripts/reset_local_data.sh app|demo
set -euo pipefail
cd "$(dirname "$0")/.."
MODE=app; ARGS=()
if [ "${1:-}" = "--demo" ]; then MODE=demo; ARGS=(--demo); fi
PORT="${PORT:-8080}"
DATA="$HOME/.verdict-local/$MODE"; mkdir -p "$DATA/ddb"
docker image inspect verdict-judge:dev >/dev/null 2>&1 || docker build -q -t verdict-judge:dev -f judge/Dockerfile . >/dev/null
IDS=()
cleanup() { for c in "${IDS[@]:-}"; do [ -n "$c" ] && docker stop -t 10 "$c" >/dev/null 2>&1 || true; done; }   # stop (not kill) so the database flushes its files
trap cleanup EXIT INT TERM
DDB=$(docker run -d --rm --user "$(id -u):$(id -g)" -v "$DATA/ddb:/data" -p 127.0.0.1::8000 amazon/dynamodb-local:latest -jar DynamoDBLocal.jar -dbPath /data -sharedDb); IDS+=("$DDB")
SQS=$(docker run -d --rm -p 127.0.0.1::9324 softwaremill/elasticmq-native:latest); IDS+=("$SQS")
port() { docker port "$1" "$2" | head -1 | sed 's/.*://'; }
DDB_URL="http://127.0.0.1:$(port "$DDB" 8000)"; SQS_URL="http://127.0.0.1:$(port "$SQS" 9324)"
for _ in $(seq 60); do
  .venv/bin/python - "$DDB_URL" "$SQS_URL" <<'PY' 2>/dev/null && break || sleep 0.5
import sys; sys.path[:0] = ["services"]
from verdict_svc import store, queueing
store.make_client(sys.argv[1]).list_tables(); queueing.make_client(sys.argv[2]).list_queues()
PY
done
PYTHONPATH=services .venv/bin/python -m verdict_svc.devstack --ddb "$DDB_URL" --sqs "$SQS_URL" --port "$PORT" --table "verdict-$MODE" --state-file "$DATA/endpoints.json" "${ARGS[@]}"
