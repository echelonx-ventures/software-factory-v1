#!/bin/bash

ROLE=$1
PROMPT=$2

MODEL=$(python3 scripts/router.py "$ROLE")

echo "Using model: $MODEL"
ollama run "$MODEL" "$PROMPT"
