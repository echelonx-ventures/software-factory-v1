# Runs AI-generated code. Never give this container secrets or network access.
FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/* \
    # Keep in step with REQUIREMENTS in workers/project_builder.py
    && pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn[standard]>=0.30,<1" "python-multipart>=0.0.20,<1" \
    && useradd --no-create-home sandbox

COPY server.py /sandbox/server.py
USER sandbox
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
CMD ["python", "/sandbox/server.py"]
