FROM python:3.11-slim

WORKDIR /app
RUN useradd --create-home appuser
USER appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "worker.py"]
