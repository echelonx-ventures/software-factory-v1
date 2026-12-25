#!/bin/bash

cd ~/projects/software-factory-v1

mkdir -p archive

for f in queue/*.json
do
  grep -q '"status": "done"' "$f" && mv "$f" archive/
done
