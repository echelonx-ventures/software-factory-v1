import os
import re
import json
import uuid
from datetime import datetime

ROOT = os.path.expanduser("~/projects/software-factory-v1")
GRAPH_DIR = os.path.join(ROOT, "graph")
os.makedirs(GRAPH_DIR, exist_ok=True)

# ==========================================================
# SOVEREIGN DYNAMIC GRAPH SYNTHESIZER V1
# Prompt -> Modules -> Dependencies -> Subtasks
# ==========================================================

BASE_MODULES = {
    "frontend": {
        "keywords": [
            "frontend","ui","website","landing page","dashboard",
            "mobile ui","next.js","react","page","portal"
        ],
        "depends_on": ["planning"],
        "subtasks": [
            "design_system",
            "responsive_layout",
            "pages_generation",
            "forms",
            "seo_meta"
        ],
        "model": "qwen3-coder-next"
    },

    "backend": {
        "keywords": [
            "backend","api","server","fastapi","node","express",
            "microservice","auth api","service"
        ],
        "depends_on": ["planning"],
        "subtasks": [
            "api_routes",
            "business_logic",
            "auth_layer",
            "validation",
            "logging"
        ],
        "model": "codestral"
    },

    "database": {
        "keywords": [
            "database","db","postgres","mysql","schema",
            "sql","migration","table"
        ],
        "depends_on": ["planning"],
        "subtasks": [
            "schema_design",
            "indexes",
            "migrations",
            "seed_data"
        ],
        "model": "deepseek-coder:6.7b"
    },

    "payments": {
        "keywords": [
            "payment","razorpay","stripe","checkout",
            "billing","invoice","subscription"
        ],
        "depends_on": ["backend","database"],
        "subtasks": [
            "payment_gateway",
            "webhooks",
            "invoice_logic",
            "refund_flow"
        ],
        "model": "codestral"
    },

    "notifications": {
        "keywords": [
            "sms","email","whatsapp","notification",
            "otp","alert","reminder"
        ],
        "depends_on": ["backend"],
        "subtasks": [
            "email_templates",
            "sms_flow",
            "whatsapp_flow",
            "scheduler"
        ],
        "model": "phi4"
    },

    "ai_engine": {
        "keywords": [
            "ai","llm","rag","chatbot","agent",
            "automation","copilot","gpt"
        ],
        "depends_on": ["backend"],
        "subtasks": [
            "prompt_system",
            "memory",
            "retrieval",
            "model_router"
        ],
        "model": "phi4"
    },

    "qa": {
        "keywords": [],
        "depends_on": [],
        "subtasks": [
            "unit_tests",
            "integration_tests",
            "e2e_tests",
            "regression_tests"
        ],
        "model": "llama3:8b"
    },

    "security": {
        "keywords": [],
        "depends_on": [],
        "subtasks": [
            "auth_audit",
            "input_validation",
            "rate_limit_review",
            "secrets_scan"
        ],
        "model": "phi4"
    },

    "release": {
        "keywords": [],
        "depends_on": [],
        "subtasks": [
            "build_check",
            "deploy_plan",
            "rollback_plan",
            "launch_checklist"
        ],
        "model": "llama3:8b"
    }
}

# ==========================================================
# HELPERS
# ==========================================================

def slug(txt):
    return re.sub(r'[^a-z0-9]+', '-', txt.lower()).strip("-")

def contains_any(prompt, words):
    p = prompt.lower()
    return any(w.lower() in p for w in words)

def detect_modules(prompt):
    found = {"planning"}

    for module, cfg in BASE_MODULES.items():
        if module in ["qa", "security", "release"]:
            continue

        if contains_any(prompt, cfg["keywords"]):
            found.add(module)

    # smart defaults
    if "frontend" not in found and "backend" not in found and "database" not in found:
        found.update(["frontend","backend"])

    if "backend" in found and "database" not in found:
        found.add("database")

    # always append governance modules
    found.update(["qa","security","release"])

    return list(found)

def dependencies(module, selected):
    if module == "planning":
        return []

    deps = BASE_MODULES.get(module, {}).get("depends_on", [])
    return [d for d in deps if d in selected]

def create_nodes(modules):
    nodes = []

    # planning first
    if "planning" in modules:
        nodes.append({
            "id": "planning",
            "type": "planning",
            "model": "phi4",
            "depends_on": [],
            "subtasks": [
                "requirements_analysis",
                "architecture_plan",
                "execution_strategy"
            ]
        })

    for m in modules:
        if m == "planning":
            continue

        cfg = BASE_MODULES[m]

        nodes.append({
            "id": m,
            "type": "module",
            "model": cfg["model"],
            "depends_on": dependencies(m, modules),
            "subtasks": cfg["subtasks"]
        })

    return nodes

def create_graph(prompt):
    modules = detect_modules(prompt)
    nodes = create_nodes(modules)

    return {
        "graph_id": str(uuid.uuid4())[:8],
        "created_at": str(datetime.utcnow()),
        "prompt": prompt,
        "modules": modules,
        "nodes": nodes
    }

# ==========================================================
# MAIN
# ==========================================================

def main():
    prompt = input("Enter Prompt: ").strip()

    graph = create_graph(prompt)

    name = slug(prompt)[:40]
    path = os.path.join(GRAPH_DIR, f"{name}.json")

    with open(path, "w") as f:
        json.dump(graph, f, indent=2)

    print("\nGRAPH CREATED:")
    print(path)
    print(json.dumps(graph, indent=2))

if __name__ == "__main__":
    main()
