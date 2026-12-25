import json
import time
from pathlib import Path
from backend.services.local_graph import graph_from_prompt

QUEUE = Path("generated/local_queue.json")
OUT = Path("generated/outputs")

def load_jobs():
    if not QUEUE.exists():
        return []
    return json.loads(QUEUE.read_text())

def save_jobs(jobs):
    QUEUE.write_text(json.dumps(jobs, indent=2))

def run():
    OUT.mkdir(parents=True, exist_ok=True)

    while True:
        jobs = load_jobs()
        changed = False

        for job in jobs:
            if job["status"] != "queued":
                continue

            job["status"] = "running"
            changed = True
            save_jobs(jobs)

            modules = graph_from_prompt(job["prompt"])
            build_dir = OUT / job["id"]
            build_dir.mkdir(parents=True, exist_ok=True)

            for mod in modules:
                f = build_dir / f"{mod}.md"
                f.write_text(
f"# {mod.upper()} OUTPUT\n\nGenerated for:\n{job['name']}\n\nPrompt:\n{job['prompt']}\n"
                )
                time.sleep(1)

            job["status"] = "done"
            changed = True
            save_jobs(jobs)

        if changed:
            save_jobs(jobs)

        time.sleep(3)

if __name__ == "__main__":
    run()
