import json, subprocess, sys

name = sys.argv[1]

with open("config/workflows.json") as f:
    wf = json.load(f)

steps = wf[name]

for s in steps:
    print("Running:", s["role"])
    subprocess.run(["bash","scripts/run_task.sh",s["role"],s["task"]])
