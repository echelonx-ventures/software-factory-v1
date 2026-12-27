# Build from the repository root: docker build -f workers/Dockerfile .
FROM python:3.11-slim

WORKDIR /app

COPY workers/requirements.txt workers/requirements.txt
RUN pip install --no-cache-dir -r workers/requirements.txt

COPY workers/ workers/

# Same user id as the API image, because both use the /data volume
RUN useradd --create-home appuser && mkdir -p /data/outputs && chown -R appuser /data
USER appuser

ENV PYTHONPATH=/app \
    WORKER_BASE=/data \
    OUTPUTS_DIR=/data/outputs

CMD ["python", "workers/worker.py"]
