MODEL_COST = {
    "phi4": 0.002,
    "codestral": 0.006,
    "deepseek-coder:6.7b": 0.003,
    "qwen3-coder-next": 0.009,
    "llama3:8b": 0.002
}

def estimate_cost(model, runs=1):
    unit = MODEL_COST.get(model, 0.003)
    return round(unit * runs, 4)

def project_estimate(graph):
    total = 0
    for node in graph.get("nodes", []):
        total += estimate_cost(node["model"])
    return round(total, 4)

if __name__ == "__main__":
    sample = {
        "nodes": [
            {"model":"phi4"},
            {"model":"codestral"},
            {"model":"qwen3-coder-next"}
        ]
    }
    print(project_estimate(sample))
