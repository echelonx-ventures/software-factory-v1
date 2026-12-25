#!/bin/bash

cd ~/projects/software-factory-v1

while true
do
  python3 workers/worker.py >> logs/worker.log 2>&1
  sleep 5
done
