#!/usr/bin/env bash

echo "Starting FastAPI..."
python -m uvicorn backend.main:app --reload --port 8000 &
API=$!

echo "Starting Real Ollama Worker..."
python real-worker/ollama_worker.py &
WORKER=$!

echo ""
echo "API Docs: http://localhost:8000/docs"
echo "Jobs API : http://localhost:8000/jobs"
echo ""

wait
