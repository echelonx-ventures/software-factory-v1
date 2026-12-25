import json
import uuid
from services.model_router import choose_model

def synthesize(prompt: str):
    prompt_lower = prompt.lower()

    nodes = []

    nodes.append({
        "seq": 1,
        "module": "planning",
        "model": choose_model("planning"),
        "depends_on": [],
        "subtasks": [
            "requirements_analysis",
            "feature_detection",
            "architecture_plan",
            "task_graph"
        ]
    })

    if any(x in prompt_lower for x in ["database","postgres","schema","sql"]):
        nodes.append({
            "seq": len(nodes)+1,
            "module": "database",
            "model": choose_model("database"),
            "depends_on": ["planning"],
            "subtasks": [
                "schema_design",
                "indexes",
                "migrations"
            ]
        })

    if any(x in prompt_lower for x in ["backend","api","auth","payment"]):
        nodes.append({
            "seq": len(nodes)+1,
            "module": "backend",
            "model": choose_model("backend"),
            "depends_on": ["planning"],
            "subtasks": [
                "routes",
                "services",
                "auth",
                "workers"
            ]
        })

    if any(x in prompt_lower for x in ["frontend","ui","dashboard","landing","next"]):
        nodes.append({
            "seq": len(nodes)+1,
            "module": "frontend",
            "model": choose_model("frontend"),
            "depends_on": ["planning"],
            "subtasks": [
                "pages",
                "components",
                "forms",
                "seo"
            ]
        })

    nodes.append({
        "seq": len(nodes)+1,
        "module": "qa",
        "model": choose_model("qa"),
        "depends_on": [],
        "subtasks": [
            "unit_tests",
            "integration_tests",
            "regression"
        ]
    })

    nodes.append({
        "seq": len(nodes)+1,
        "module": "security",
        "model": choose_model("security"),
        "depends_on": [],
        "subtasks": [
            "auth_audit",
            "rate_limit",
            "secrets_scan"
        ]
    })

    nodes.append({
        "seq": len(nodes)+1,
        "module": "review",
        "model": choose_model("review"),
        "depends_on": [],
        "subtasks": [
            "merge_outputs",
            "upgrade_quality",
            "fix_conflicts"
        ]
    })

    nodes.append({
        "seq": len(nodes)+1,
        "module": "release",
        "model": choose_model("release"),
        "depends_on": ["review"],
        "subtasks": [
            "package",
            "versioning",
            "deploy_plan"
        ]
    })

    return {
        "graph_id": str(uuid.uuid4()),
        "prompt": prompt,
        "nodes": nodes
    }

if __name__ == "__main__":
    g = synthesize("Build SaaS with frontend backend database auth dashboard")
    print(json.dumps(g, indent=2))
