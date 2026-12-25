def choose_model(task_type):
    mapping = {
        "planning": "phi4",
        "frontend": "qwen3-coder-next",
        "backend": "codestral",
        "database": "deepseek-coder:6.7b",
        "qa": "llama3:8b"
    }
    return mapping.get(task_type, "phi4")
