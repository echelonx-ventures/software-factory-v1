FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home appuser && mkdir -p /data/outputs && chown -R appuser /data
USER appuser

ENV APP_DATA_DIR=/data \
    OUTPUTS_DIR=/data/outputs
EXPOSE 8000

# Keeps idle connections far longer than the website does (4 seconds). With the default of 2, the
# website could reuse one just as it was being closed, and that request failed.
CMD ["gunicorn", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "4", "--keep-alive", "75", "main:app"]
