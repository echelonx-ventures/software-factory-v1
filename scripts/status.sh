#!/bin/bash

echo "=== OUTPUT FILES ==="
ls -lah outputs | tail -10

echo ""
echo "=== QUEUE ==="
ls queue

echo ""
echo "=== MODELS ==="
ollama list
