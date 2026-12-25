"""
Template Engine for AI Production OS.

Loads project templates from templates/catalog.json and applies them
to pre-fill prompts, modules, and recommended models.

Built-in templates:
- saas_crm: full CRM with auth, dashboard, leads
- marketplace: two-sided marketplace with payments
- landing_page: single-page with SEO, forms, analytics
- erp_system: full ERP with inventory, orders, reports
- education_platform: LMS with courses, quizzes, progress
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog

logger = structlog.get_logger("templates")

# ---------------------------------------------------------------------------
# Template definitions
# ---------------------------------------------------------------------------

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
CATALOG_FILE = TEMPLATE_DIR / "catalog.json"

BUILTIN_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "saas_crm": {
        "name": "saas_crm",
        "display_name": "SaaS CRM",
        "description": "Full CRM with authentication, dashboard, leads, and deals pipeline",
        "default_prompt": (
            "Build a SaaS CRM application with user authentication, a main dashboard, "
            "lead management with pipeline stages, deal tracking, contact management, "
            "and reporting/analytics."
        ),
        "modules": [
            {"seq": 1, "module_key": "planning", "model_name": "phi4"},
            {"seq": 2, "module_key": "database", "model_name": "deepseek-coder:6.7b"},
            {"seq": 3, "module_key": "auth", "model_name": "codestral"},
            {"seq": 4, "module_key": "dashboard", "model_name": "qwen3-coder-next"},
            {"seq": 5, "module_key": "leads", "model_name": "codestral"},
            {"seq": 6, "module_key": "deals", "model_name": "codestral"},
            {"seq": 7, "module_key": "reports", "model_name": "phi4"},
            {"seq": 8, "module_key": "frontend", "model_name": "qwen3-coder-next"},
            {"seq": 9, "module_key": "qa", "model_name": "llama3:8b"},
            {"seq": 10, "module_key": "release", "model_name": "phi4"},
        ],
        "recommended_models": {
            "frontend": "Next.js",
            "backend": "FastAPI",
            "database": "PostgreSQL",
            "auth": "JWT + OAuth2",
            "queue": "Redis",
        },
        "price": 99,
    },
    "marketplace": {
        "name": "marketplace",
        "display_name": "Marketplace App",
        "description": "Two-sided marketplace with buyers, sellers, listings, and payments",
        "default_prompt": (
            "Build a two-sided marketplace application with buyer and seller accounts, "
            "product listings, search and filtering, shopping cart, payment processing, "
            "order management, reviews, and admin dashboard."
        ),
        "modules": [
            {"seq": 1, "module_key": "planning", "model_name": "phi4"},
            {"seq": 2, "module_key": "database", "model_name": "deepseek-coder:6.7b"},
            {"seq": 3, "module_key": "auth", "model_name": "codestral"},
            {"seq": 4, "module_key": "listings", "model_name": "codestral"},
            {"seq": 5, "module_key": "search", "model_name": "codestral"},
            {"seq": 6, "module_key": "payments", "model_name": "qwen3-coder-next"},
            {"seq": 7, "module_key": "orders", "model_name": "codestral"},
            {"seq": 8, "module_key": "reviews", "model_name": "phi4"},
            {"seq": 9, "module_key": "frontend", "model_name": "qwen3-coder-next"},
            {"seq": 10, "module_key": "qa", "model_name": "llama3:8b"},
            {"seq": 11, "module_key": "release", "model_name": "phi4"},
        ],
        "recommended_models": {
            "frontend": "Next.js",
            "backend": "FastAPI",
            "database": "PostgreSQL",
            "payments": "Stripe",
            "search": "Meilisearch",
        },
        "price": 149,
    },
    "landing_page": {
        "name": "landing_page",
        "display_name": "Landing Page",
        "description": "Single-page site with SEO optimization, contact forms, and analytics",
        "default_prompt": (
            "Build a modern landing page with SEO optimization, responsive design, "
            "contact forms, analytics integration, newsletter signup, and social proof sections."
        ),
        "modules": [
            {"seq": 1, "module_key": "planning", "model_name": "phi4"},
            {"seq": 2, "module_key": "frontend", "model_name": "qwen3-coder-next"},
            {"seq": 3, "module_key": "seo", "model_name": "phi4"},
            {"seq": 4, "module_key": "forms", "model_name": "codestral"},
            {"seq": 5, "module_key": "analytics", "model_name": "phi4"},
            {"seq": 6, "module_key": "qa", "model_name": "llama3:8b"},
            {"seq": 7, "module_key": "release", "model_name": "phi4"},
        ],
        "recommended_models": {
            "frontend": "Next.js",
            "css": "Tailwind CSS",
            "analytics": "Plausible/GA4",
            "forms": "Serverless functions",
        },
        "price": 49,
    },
    "erp_system": {
        "name": "erp_system",
        "display_name": "ERP System",
        "description": "Full ERP with inventory, orders, invoices, and financial reports",
        "default_prompt": (
            "Build an ERP system with inventory management, purchase orders, sales orders, "
            "invoicing, accounts receivable/payable, warehouse management, "
            "and comprehensive financial reporting."
        ),
        "modules": [
            {"seq": 1, "module_key": "planning", "model_name": "phi4"},
            {"seq": 2, "module_key": "database", "model_name": "deepseek-coder:6.7b"},
            {"seq": 3, "module_key": "auth", "model_name": "codestral"},
            {"seq": 4, "module_key": "inventory", "model_name": "codestral"},
            {"seq": 5, "module_key": "orders", "model_name": "codestral"},
            {"seq": 6, "module_key": "invoices", "model_name": "qwen3-coder-next"},
            {"seq": 7, "module_key": "warehouse", "model_name": "codestral"},
            {"seq": 8, "module_key": "reports", "model_name": "phi4"},
            {"seq": 9, "module_key": "dashboard", "model_name": "qwen3-coder-next"},
            {"seq": 10, "module_key": "qa", "model_name": "llama3:8b"},
            {"seq": 11, "module_key": "release", "model_name": "phi4"},
        ],
        "recommended_models": {
            "frontend": "Next.js",
            "backend": "FastAPI",
            "database": "PostgreSQL",
            "reports": "Jinja2 + PDF",
            "queue": "Redis + Celery",
        },
        "price": 299,
    },
    "education_platform": {
        "name": "education_platform",
        "display_name": "Education Platform (LMS)",
        "description": "Learning management system with courses, quizzes, and progress tracking",
        "default_prompt": (
            "Build an education platform / LMS with course creation, enrollment, "
            "video lessons, quizzes, assignments, progress tracking, certificates, "
            "and a student dashboard."
        ),
        "modules": [
            {"seq": 1, "module_key": "planning", "model_name": "phi4"},
            {"seq": 2, "module_key": "database", "model_name": "deepseek-coder:6.7b"},
            {"seq": 3, "module_key": "auth", "model_name": "codestral"},
            {"seq": 4, "module_key": "courses", "model_name": "codestral"},
            {"seq": 5, "module_key": "lessons", "model_name": "qwen3-coder-next"},
            {"seq": 6, "module_key": "quizzes", "model_name": "codestral"},
            {"seq": 7, "module_key": "progress", "model_name": "phi4"},
            {"seq": 8, "module_key": "certificates", "model_name": "phi4"},
            {"seq": 9, "module_key": "frontend", "model_name": "qwen3-coder-next"},
            {"seq": 10, "module_key": "qa", "model_name": "llama3:8b"},
            {"seq": 11, "module_key": "release", "model_name": "phi4"},
        ],
        "recommended_models": {
            "frontend": "Next.js",
            "backend": "FastAPI",
            "database": "PostgreSQL",
            "video": "Mux/Vimeo",
            "payments": "Stripe",
        },
        "price": 249,
    },
}


# ---------------------------------------------------------------------------
# Catalog loading
# ---------------------------------------------------------------------------

def load_catalog() -> Dict[str, Any]:
    """
    Load the template catalog from catalog.json and merge with built-in templates.

    Returns a dict mapping template name -> template config.
    """
    catalog: Dict[str, Any] = {}

    # Start with built-in templates
    for name, config in BUILTIN_TEMPLATES.items():
        catalog[name] = config

    # Load external catalog (overrides/extends built-ins)
    try:
        with open(CATALOG_FILE, "r") as f:
            raw = json.load(f)

        for entry in raw.get("templates", []):
            # Use explicit "key" if present, otherwise derive from name
            entry_name = entry.get("key", "")
            if not entry_name:
                entry_name = entry.get("name", "").lower().replace(" ", "_")
            if entry_name in catalog:
                # Merge: external catalog can override price
                catalog[entry_name]["price"] = entry.get(
                    "price", catalog[entry_name]["price"]
                )
                catalog[entry_name]["display_name"] = entry.get(
                    "name", catalog[entry_name]["display_name"]
                )
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        pass  # Use built-ins only

    return catalog


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# Cache the loaded catalog
_catalog: Optional[Dict[str, Any]] = None


def _get_catalog() -> Dict[str, Any]:
    global _catalog
    if _catalog is None:
        _catalog = load_catalog()
    return _catalog


def get_template(name: str) -> Optional[Dict[str, Any]]:
    """
    Get a template configuration by name.

    Parameters
    ----------
    name : str
        Template name (e.g., ``"saas_crm"``, ``"marketplace"``).

    Returns
    -------
    dict | None
        Template configuration, or ``None`` if not found.
    """
    catalog = _get_catalog()
    return catalog.get(name)


def list_templates() -> List[Dict[str, Any]]:
    """
    Return all available template names and display info.

    Returns
    -------
    list[dict]
        ``[{"name": str, "display_name": str, "description": str, "price": int}, ...]``
    """
    catalog = _get_catalog()
    return [
        {
            "name": t["name"],
            "display_name": t["display_name"],
            "description": t["description"],
            "price": t.get("price", 0),
        }
        for t in catalog.values()
    ]


def apply_template(
    project: Dict[str, Any],
    template_name: str,
) -> Dict[str, Any]:
    """
    Apply a template to a project.

    Fills in:
    - ``prompt`` from template defaults (if not already set)
    - ``graph`` with recommended modules
    - ``stack`` with recommended technology choices

    Parameters
    ----------
    project : dict
        Project dict with keys like ``name``, ``prompt``, ``graph``, ``stack``.
    template_name : str
        Name of the template to apply.

    Returns
    -------
    dict
        Updated project dict.

    Raises
    ------
    ValueError
        If the template is not found.
    """
    template = get_template(template_name)
    if template is None:
        available = ", ".join(sorted(_get_catalog().keys()))
        raise ValueError(
            f"Template '{template_name}' not found. Available: {available}"
        )

    # Pre-fill prompt if empty
    if not project.get("prompt"):
        project["prompt"] = template["default_prompt"]

    # Set up modules graph
    project["graph"] = {"nodes": template["modules"]}

    # Set recommended models/stack
    if "stack" not in project or not project["stack"]:
        project["stack"] = template["recommended_models"]

    # Record which template was applied
    if "meta" not in project:
        project["meta"] = {}
    project["meta"]["template"] = template_name
    project["meta"]["template_applied_at"] = datetime.now(timezone.utc).isoformat()

    logger.info("template_applied", template=template_name, project=project.get("name"))
    return project


def validate_template_name(name: str) -> bool:
    """Check if a template name exists in the catalog."""
    return name in _get_catalog()
