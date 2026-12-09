#!/bin/sh
# Start the mock tools on the loopback interface only, wait until they answer, then run the agent.
set -e
cd /app/mock-tools
FAILURE_RATE="${FAILURE_RATE:-0.15}" MIN_DELAY_MS="${MIN_DELAY_MS:-1000}" MAX_DELAY_MS="${MAX_DELAY_MS:-3000}" \
  python -m uvicorn app:app --host 127.0.0.1 --port 8081 --log-level warning &
cd /app
for _ in $(seq 1 30); do
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health')" 2>/dev/null && break
  sleep 1
done
exec python -m uvicorn agent.app:app --host 0.0.0.0 --port "${PORT:-10000}"
