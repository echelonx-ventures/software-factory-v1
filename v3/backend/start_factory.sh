#!/bin/bash

cd ~/projects/software-factory-v1

nohup bash daemon/worker_loop.sh >/dev/null 2>&1 &

nohup bash -c "cd v3/backend && uvicorn main:app --port 7790" >/dev/null 2>&1 &

nohup bash -c "cd v3/frontend && npm run dev -- -p 3001" >/dev/null 2>&1 &

echo "Factory Started"
