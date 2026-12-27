#!/bin/sh
# Starts the whole platform in one container: gateway, console and both workers.
set -e

PORT="${PORT:-8000}"
export TOMATO_GATEWAY_URL="${TOMATO_GATEWAY_URL:-http://127.0.0.1:$PORT}"

python -m alembic upgrade head
python -m scripts.seed_refund_data

# Restart a worker if it ever stops.
keep_running() {
  while true; do
    python -m "$1" || true
    echo "$1 stopped, restarting"
    sleep 2
  done
}
keep_running app.workers.trace_worker &
keep_running app.workers.eval_worker &

exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers "${WEB_CONCURRENCY:-2}" --no-access-log
