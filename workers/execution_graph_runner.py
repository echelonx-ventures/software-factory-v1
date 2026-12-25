import os
import json
import time
from pathlib import Path

ROOT = os.path.expanduser("~/projects/software-factory-v1")
CFG = os.path.join(ROOT, "config", "execution_graph_v2.json")

def load():
    with open(CFG, "r") as f:
        return json.load(f)

def ensure(path):
    p = Path(path)
    if "." in p.name:
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_text(f"Generated artifact: {p.name}\n")
    else:
        p.mkdir(parents=True, exist_ok=True)

def done(state, node_id):
    return state.get(node_id) == "done"

def ready(node, state):
    deps = node.get("depends_on", [])
    return all(done(state, d) for d in deps)

def run_node(node):
    print(f"RUNNING: {node['id']} -> {node['title']}")
    time.sleep(1)

    for out in node.get("outputs", []):
        ensure(os.path.join(ROOT, out))

def main():
    cfg = load()
    nodes = cfg["graph"]
    state = {}

    while True:
        progressed = False

        for node in nodes:
            nid = node["id"]

            if nid in state:
                continue

            if ready(node, state):
                run_node(node)
                state[nid] = "done"
                progressed = True

        if len(state) == len(nodes):
            print("ALL TASKS COMPLETED")
            break

        if not progressed:
            print("BLOCKED GRAPH OR MISSING DEPENDENCY")
            break

if __name__ == "__main__":
    main()
