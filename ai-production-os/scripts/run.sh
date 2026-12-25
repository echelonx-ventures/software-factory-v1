#!/bin/bash
cd ~/projects/software-factory-v1/ai-production-os

python3 - <<PY
import sqlite3, os
os.makedirs("database", exist_ok=True)
db=sqlite3.connect("database/app.db")
db.execute("""
CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY,
 name TEXT,
 prompt TEXT,
 status TEXT,
 output TEXT,
 created_at TEXT
)
""")
db.commit()
db.close()
print("DB READY")
PY

echo "Start backend manually:"
echo "cd ~/projects/software-factory-v1/ai-production-os/backend && uvicorn main:app --reload --port 8000"

echo "Start worker manually:"
echo "cd ~/projects/software-factory-v1/ai-production-os/workers && python3 worker.py"

echo "Open frontend/index.html"
