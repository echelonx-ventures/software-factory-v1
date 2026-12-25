#!/usr/bin/env bash

echo "Starting API..."
python -m uvicorn backend.main:app --reload --port 8000 &
API_PID=$!

echo "Starting Worker..."
python workers/local_worker.py &
WORKER_PID=$!

echo ""
echo "API: http://localhost:8000/docs"
echo "Press CTRL+C to stop"

wait
