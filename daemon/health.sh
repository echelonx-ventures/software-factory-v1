#!/bin/bash

echo "=== HEALTH CHECK ==="

curl -s http://localhost:7790 || echo "Backend Down"

echo ""
echo "Backend Port:"
lsof -i :7790 | grep LISTEN

echo ""
echo "Frontend Port:"
lsof -i :3001 | grep LISTEN

echo ""
echo "Recent Logs:"
tail -10 logs/events.log
