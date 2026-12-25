import os
import json
import uuid
import argparse
import datetime
from flask import Flask, request, jsonify, render_template
import secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

for folder in ["graph", "queue", "outputs", "prompts"]:
    os.makedirs(os.path.join(BASE_DIR, folder), exist_ok=True)

MODEL_MAP = {
    "planning": "phi4",
    "frontend": "qwen3-coder-next",
    "backend": "codestral",
    "database": "deepseek-coder:6.7b",
    "qa": "llama3:8b",
    "security": "phi4",
    "release": "llama3:8b"
}

KEYWORDS = {
    "frontend": ["frontend", "ui", "react", "next.js", "website", "landing"],
    "backend": ["backend", "api", "server", "service", "webhook"],
    "database": ["database", "db", "postgres", "schema", "sql"],
    "qa": ["qa", "test", "testing", "bug"],
    "security": ["security", "auth", "fraud", "abuse"],
    "release": ["deploy", "release", "launch", "production"],
    "planning": ["build", "platform", "app", "software", "system"]
}

SUBTASKS = {
    "planning": ["requirements", "architecture", "roadmap"],
    "frontend": ["design_system", "pages", "forms", "seo"],
    "backend": ["routes", "business_logic", "validation"],
    "database": ["schema_design", "indexes", "migrations"],
    "qa": ["unit_tests", "integration_tests", "regression_tests"],
    "security": ["auth_audit", "rate_limits", "secrets_scan"],
    "release": ["build_check", "deploy_plan", "rollback_plan"]
}


def detect_modules(prompt):
    prompt = prompt.lower()
    modules = []

    for module, words in KEYWORDS.items():
        for word in words:
            if word in prompt:
                modules.append(module)
                break

    if "planning" not in modules:
        modules.insert(0, "planning")

    return list(dict.fromkeys(modules))


def build_graph(prompt):
    modules = detect_modules(prompt)
    nodes = []

    for index, module in enumerate(modules, start=1):
        node = {
            "seq": index,
            "id": module,
            "module": module,
            "model": MODEL_MAP.get(module, "phi4"),
            "depends_on": [] if module == "planning" else ["planning"],
            "subtasks": SUBTASKS.get(module, ["task1", "task2"])
        }
        nodes.append(node)

    graph_id = str(uuid.uuid4())[:8]

    graph = {
        "graph_id": graph_id,
        "created_at": str(datetime.datetime.now()),
        "prompt": prompt,
        "nodes": nodes
    }

    graph_file = os.path.join(BASE_DIR, "graph", f"{graph_id}.json")
    with open(graph_file, "w") as f:
        json.dump(graph, f, indent=2)

    return graph


def queue_graph(graph):
    queue_data = {
        "id": graph["graph_id"],
        "status": "queued",
        "created_at": str(datetime.datetime.now()),
        "jobs": graph["nodes"]
    }

    queue_file = os.path.join(BASE_DIR, "queue", f"{graph['graph_id']}.json")
    with open(queue_file, "w") as f:
        json.dump(queue_data, f, indent=2)

    return queue_data


app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", secrets.token_hex(32))
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5MB max request body


@app.route("/", methods=["GET", "POST"])
def home():
    prompt = "Build a consultancy platform with frontend backend database qa release"
    graph = None

    if request.method == "POST":
        # CSRF validation
        token = request.form.get("csrf_token", "")
        if not token or token != request.cookies.get("csrf_token", ""):
            return jsonify({"error": "CSRF token missing or invalid"}), 403

        prompt = request.form["prompt"]
        graph = build_graph(prompt)

        if request.form["action"] == "queue":
            queue_graph(graph)

    graph_json = json.dumps(graph, indent=2) if graph else ""
    csrf_token = request.cookies.get("csrf_token", secrets.token_hex(32))

    response = render_template(
        "index.html",
        prompt=prompt,
        graph=graph,
        graph_json=graph_json,
        csrf_token=csrf_token,
    )
    return response


@app.route("/api/generate", methods=["POST"])
def api_generate():
    data = request.get_json(force=True)
    prompt = data.get("prompt", "")
    graph = build_graph(prompt)
    return jsonify(graph)


@app.route("/api/queue", methods=["POST"])
def api_queue():
    data = request.get_json(force=True)
    prompt = data.get("prompt", "")
    graph = build_graph(prompt)
    result = queue_graph(graph)
    return jsonify(result)


@app.after_request
def set_csrf_cookie(response):
    if not request.cookies.get("csrf_token"):
        response.set_cookie("csrf_token", secrets.token_hex(32), httponly=False, samesite="Lax")
    return response


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", help="Prompt text OR file path")
    parser.add_argument("--queue", action="store_true")
    parser.add_argument("--port", type=int, default=5000)

    args = parser.parse_args()

    if args.cli:
        if os.path.exists(args.cli):
            with open(args.cli, "r") as f:
                prompt = f.read()
        else:
            prompt = args.cli

        graph = build_graph(prompt)

        if args.queue:
            queue_graph(graph)

        print(json.dumps(graph, indent=2))

    else:
        debug_mode = os.environ.get("DEBUG", "False").lower() in ("true", "1", "yes")
        app.run(host="0.0.0.0", port=args.port, debug=debug_mode)
