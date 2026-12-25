"""
Unit tests for core.template_engine module.

Tests all 5 built-in templates, apply_template, catalog loading,
and unknown template handling.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# Built-in template tests
# ---------------------------------------------------------------------------


def test_builtin_template_saas_crm() -> None:
    """SaaS CRM template should have correct structure."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("saas_crm")
    assert tpl is not None
    assert tpl["name"] == "saas_crm"
    assert "CRM" in tpl["display_name"]
    assert len(tpl["modules"]) == 10
    assert tpl["recommended_models"]["frontend"] == "Next.js"
    assert tpl["recommended_models"]["backend"] == "FastAPI"
    assert tpl["price"] == 99


def test_builtin_template_marketplace() -> None:
    """Marketplace template should have payments module."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("marketplace")
    assert tpl is not None
    assert tpl["name"] == "marketplace"
    assert len(tpl["modules"]) == 11
    module_keys = [m["module_key"] for m in tpl["modules"]]
    assert "payments" in module_keys
    assert "search" in module_keys
    assert tpl["price"] == 149


def test_builtin_template_landing_page() -> None:
    """Landing page template should be lightweight."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("landing_page")
    assert tpl is not None
    assert tpl["name"] == "landing_page"
    assert len(tpl["modules"]) == 7
    module_keys = [m["module_key"] for m in tpl["modules"]]
    assert "seo" in module_keys
    assert "forms" in module_keys
    assert "analytics" in module_keys
    assert tpl["price"] == 49


def test_builtin_template_erp_system() -> None:
    """ERP template should have inventory and warehouse modules."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("erp_system")
    assert tpl is not None
    assert tpl["name"] == "erp_system"
    assert len(tpl["modules"]) == 11
    module_keys = [m["module_key"] for m in tpl["modules"]]
    assert "inventory" in module_keys
    assert "warehouse" in module_keys
    assert "invoices" in module_keys
    assert tpl["price"] == 299


def test_builtin_template_education_platform() -> None:
    """Education platform should have courses, quizzes, and progress modules."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("education_platform")
    assert tpl is not None
    assert tpl["name"] == "education_platform"
    assert len(tpl["modules"]) == 11
    module_keys = [m["module_key"] for m in tpl["modules"]]
    assert "courses" in module_keys
    assert "quizzes" in module_keys
    assert "progress" in module_keys
    assert "certificates" in module_keys
    assert tpl["price"] == 249


# ---------------------------------------------------------------------------
# Unknown template returns None
# ---------------------------------------------------------------------------


def test_unknown_template_returns_none() -> None:
    """get_template should return None for unknown template names."""
    from ai_production_os.core.template_engine import get_template

    result = get_template("nonexistent_template_xyz")
    assert result is None


def test_validate_template_name() -> None:
    """validate_template_name should return True for valid names."""
    from ai_production_os.core.template_engine import validate_template_name

    assert validate_template_name("saas_crm") is True
    assert validate_template_name("marketplace") is True
    assert validate_template_name("does_not_exist") is False


# ---------------------------------------------------------------------------
# apply_template tests
# ---------------------------------------------------------------------------


def test_apply_template_pre_fills_modules() -> None:
    """apply_template should fill in modules graph and recommended stack."""
    from ai_production_os.core.template_engine import apply_template

    project = {"name": "My App", "prompt": "", "graph": {}, "stack": {}}
    result = apply_template(project, "saas_crm")

    assert "nodes" in result["graph"]
    assert len(result["graph"]["nodes"]) == 10
    assert result["stack"]["frontend"] == "Next.js"
    assert result["stack"]["backend"] == "FastAPI"
    assert result["meta"]["template"] == "saas_crm"


def test_apply_template_fills_prompt() -> None:
    """apply_template should fill prompt if empty."""
    from ai_production_os.core.template_engine import apply_template

    project = {"name": "My App", "prompt": "", "graph": {}, "stack": {}}
    result = apply_template(project, "saas_crm")

    assert result["prompt"].startswith("Build a SaaS CRM")


def test_apply_template_preserves_existing_prompt() -> None:
    """apply_template should not overwrite an existing prompt."""
    from ai_production_os.core.template_engine import apply_template

    project = {"name": "My App", "prompt": "My custom prompt", "graph": {}, "stack": {}}
    result = apply_template(project, "saas_crm")

    assert result["prompt"] == "My custom prompt"


def test_apply_template_unknown_raises() -> None:
    """apply_template should raise ValueError for unknown templates."""
    from ai_production_os.core.template_engine import apply_template

    project = {"name": "My App", "prompt": "", "graph": {}, "stack": {}}
    with pytest.raises(ValueError, match="not found"):
        apply_template(project, "ghost_template")


def test_apply_template_sets_meta() -> None:
    """apply_template should set template metadata."""
    from ai_production_os.core.template_engine import apply_template

    project = {"name": "My App", "prompt": "", "graph": {}, "stack": {}}
    result = apply_template(project, "marketplace")

    assert "meta" in result
    assert result["meta"]["template"] == "marketplace"
    assert "template_applied_at" in result["meta"]


# ---------------------------------------------------------------------------
# list_templates tests
# ---------------------------------------------------------------------------


def test_list_templates_returns_all_builtins() -> None:
    """list_templates should return all 5 built-in templates."""
    from ai_production_os.core.template_engine import list_templates

    templates = list_templates()
    names = [t["name"] for t in templates]
    assert "saas_crm" in names
    assert "marketplace" in names
    assert "landing_page" in names
    assert "erp_system" in names
    assert "education_platform" in names


def test_list_templates_has_required_fields() -> None:
    """list_templates entries should have name, display_name, description, price."""
    from ai_production_os.core.template_engine import list_templates

    templates = list_templates()
    for tpl in templates:
        assert "name" in tpl
        assert "display_name" in tpl
        assert "description" in tpl
        assert "price" in tpl


# ---------------------------------------------------------------------------
# catalog loading tests
# ---------------------------------------------------------------------------


def test_load_catalog_includes_builtins() -> None:
    """load_catalog should include all built-in templates."""
    from ai_production_os.core.template_engine import load_catalog

    catalog = load_catalog()
    assert "saas_crm" in catalog
    assert "marketplace" in catalog
    assert "landing_page" in catalog
    assert "erp_system" in catalog
    assert "education_platform" in catalog


@patch("ai_production_os.core.template_engine.CATALOG_FILE")
def test_load_catalog_with_missing_file(mock_catalog_file: Any) -> None:
    """load_catalog should fall back to built-ins when catalog.json is missing."""
    from pathlib import Path
    mock_catalog_file.__truediv__ = lambda self, x: Path("/nonexistent/catalog.json")
    mock_catalog_file.exists.return_value = False
    mock_catalog_file.__fspath__ = lambda self: "/nonexistent"

    # Force reimport of catalog
    import ai_production_os.core.template_engine as te
    te._catalog = None  # Reset cache

    catalog = te.load_catalog()
    assert "saas_crm" in catalog


def test_module_sequence_ordering() -> None:
    """Template modules should be ordered by seq."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("saas_crm")
    seqs = [m["seq"] for m in tpl["modules"]]
    assert seqs == sorted(seqs)


def test_module_default_model() -> None:
    """Template modules should have model_name field."""
    from ai_production_os.core.template_engine import get_template

    tpl = get_template("saas_crm")
    for module in tpl["modules"]:
        assert "module_key" in module
        assert "model_name" in module
        assert "seq" in module
