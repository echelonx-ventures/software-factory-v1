#!/bin/bash

ROLE=$1
TASK=$2
STAMP=$(date +%Y%m%d_%H%M%S)

MODEL=$(python3 scripts/router.py "$ROLE")

mkdir -p outputs reports

PROMPT="$TASK"

if [ -f templates/${ROLE}_prompt.txt ]; then
  PREFIX=$(cat templates/${ROLE}_prompt.txt)
  PROMPT="$PREFIX

$TASK"
fi

FILE="outputs/${STAMP}_${ROLE}.md"

echo "Using model: $MODEL"

ollama run "$MODEL" "$PROMPT" > "$FILE"

python3 quality/clean.py "$FILE"

python3 quality/score.py "$ROLE" "$FILE" > "reports/${STAMP}_${ROLE}.json"

echo "Saved: $FILE"
