def choose_model(task_type: str) -> str:
    mapping = {
        "planning": "phi4",
        "database": "deepseek-coder:6.7b",
        "backend": "codestral",
        "frontend": "qwen3-coder-next",
        "qa": "llama3:8b",
        "security": "phi4",
        "review": "phi4",
        "release": "phi4"
    }
    return mapping.get(task_type, "phi4")
