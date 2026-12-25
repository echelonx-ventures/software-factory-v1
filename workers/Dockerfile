FROM python:3.11-slim

WORKDIR /app
RUN useradd --create-home appuser
USER appuser

# Copy worker dependencies first (layer caching)
COPY workers/requirements.txt /app/workers/requirements.txt
RUN pip install --no-cache-dir -r /app/workers/requirements.txt

# Copy worker source code
COPY workers/ /app/workers/

# Copy ai-production-os core for shared logging config
COPY ai-production-os/core/ /app/ai_production_os/core/
RUN touch /app/ai_production_os/__init__.py

# Create output and log directories
RUN mkdir -p /app/outputs /app/logs

ENV PYTHONPATH=/app

CMD ["python", "workers/worker.py"]
