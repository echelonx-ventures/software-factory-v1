def graph_from_prompt(prompt: str):
    p = prompt.lower()

    nodes = ["planning"]

    if any(x in p for x in ["db", "database", "postgres", "sql"]):
        nodes.append("database")

    if any(x in p for x in ["api", "backend", "auth", "payment"]):
        nodes.append("backend")

    if any(x in p for x in ["ui", "frontend", "dashboard", "landing"]):
        nodes.append("frontend")

    nodes += ["qa", "review", "release"]

    return nodes
