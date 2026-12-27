# Build from ai-production-os: docker build -f backup/Dockerfile .
# Based on the database's own image, so that pg_dump matches the server.
FROM postgres:16

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates python3 python3-cryptography python3-psycopg2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backup/*.py ./
COPY platform_config/ platform_config/

ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python3", "/app/backup.py"]
CMD []
