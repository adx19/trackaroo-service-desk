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
USER app
EXPOSE 8000
CMD ["uvicorn", "agent.app:app", "--host", "0.0.0.0", "--port", "8000"]
