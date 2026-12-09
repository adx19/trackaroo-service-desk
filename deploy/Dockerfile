# Live demo image for Render (one free web service): the agent serves /, /app, /process and /health on
# $PORT; the kit's mock tools run beside it on 127.0.0.1, so their /admin endpoints are not reachable.
# Local runs and grading use docker-compose.yml instead.
FROM python:3.15-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY agent/requirements.txt agent/requirements.txt
RUN pip install --no-cache-dir -r agent/requirements.txt && useradd --create-home app
COPY schema schema
COPY agent agent
COPY web web
COPY dev/labelled/threads dev/labelled/threads
COPY dev/unlabelled/threads dev/unlabelled/threads
COPY mock-tools/app.py mock-tools/app.py
COPY mock-tools/data mock-tools/data
COPY deploy/preload.json deploy/start.sh deploy/
USER app
ENV MOCK_TOOLS_URL=http://127.0.0.1:8081 PRELOAD_PATH=/app/deploy/preload.json PUBLIC_DEMO=1
CMD ["sh", "deploy/start.sh"]
