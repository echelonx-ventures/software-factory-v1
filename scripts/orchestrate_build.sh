
#!/bin/bash

PROJECT=$1

FRONTEND_MODEL=$2

BACKEND_MODEL=$3

DB_MODEL=$4

COPY_MODEL=$5

QA_MODEL=$6

BASE=~/projects/software-factory-v1

APP=$BASE/apps/$PROJECT

mkdir -p "$APP/frontend" "$APP/backend" "$APP/database" "$APP/copy" "$APP/qa"

echo "Starting parallel build for $PROJECT"

# FRONTEND

(

echo "Frontend by $FRONTEND_MODEL" > "$APP/frontend/build.txt"

ollama run "$FRONTEND_MODEL" "Build premium landing page UI for $PROJECT" > "$APP/frontend/output.md"

) &

# BACKEND

(

echo "Backend by $BACKEND_MODEL" > "$APP/backend/build.txt"

ollama run "$BACKEND_MODEL" "Build FastAPI backend for $PROJECT" > "$APP/backend/output.md"

) &

# DATABASE

(

echo "Database by $DB_MODEL" > "$APP/database/build.txt"

ollama run "$DB_MODEL" "Design PostgreSQL schema for $PROJECT" > "$APP/database/output.sql"

) &

# COPY

(

echo "Copy by $COPY_MODEL" > "$APP/copy/build.txt"

ollama run "$COPY_MODEL" "Write India market sales copy for $PROJECT" > "$APP/copy/output.md"

) &

# QA

(

echo "QA by $QA_MODEL" > "$APP/qa/build.txt"

ollama run "$QA_MODEL" "Create QA checklist for $PROJECT" > "$APP/qa/output.md"

) &

wait

echo "DONE" > "$APP/status.txt"

echo "Build complete: $APP"

