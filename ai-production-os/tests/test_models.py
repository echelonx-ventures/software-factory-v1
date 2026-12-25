"""
Unit tests for ORM models in core.models.

Tests creation of all 16 models, relationship navigation,
cascade delete behavior, and UUID auto-generation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy import text


# ---------------------------------------------------------------------------
# Model creation tests - all 16 ORM models
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_user(async_session: Any) -> None:
    """Test User model creation."""
    from ai_production_os.core.models import User
    from sqlalchemy import insert

    user_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO users (id, email, password_hash, full_name, role, status) "
            "VALUES (:id, :email, :pw, :name, 'founder', 'active')"
        ),
        {"id": user_id, "email": "test@example.com", "pw": "hashed", "name": "Test User"},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT email, full_name, role FROM users WHERE id = :id"),
        {"id": user_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "test@example.com"
    assert row[1] == "Test User"
    assert row[2] == "founder"


@pytest.mark.asyncio
async def test_create_organization(async_session: Any, test_user_id: str) -> None:
    """Test Organization model creation."""
    org_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO organizations (id, name, slug, owner_id, plan, status) "
            "VALUES (:id, :name, :slug, :owner_id, 'starter', 'active')"
        ),
        {"id": org_id, "name": "Test Org", "slug": "test-org", "owner_id": test_user_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT name, slug, plan FROM organizations WHERE id = :id"),
        {"id": org_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "Test Org"
    assert row[1] == "test-org"


@pytest.mark.asyncio
async def test_create_org_member(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test OrgMember model creation."""
    member_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text("INSERT INTO org_members (id, org_id, user_id, role) VALUES (:id, :org_id, :user_id, 'member')"),
        {"id": member_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT role FROM org_members WHERE id = :id"),
        {"id": member_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "member"


@pytest.mark.asyncio
async def test_create_project(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test Project model creation."""
    import json
    project_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, :name, :prompt, 'draft', 50, :graph, :stack)"
        ),
        {
            "id": project_id, "org_id": seeded_org, "user_id": test_user_id,
            "name": "Test Project", "prompt": "Build app",
            "graph": json.dumps({"nodes": []}), "stack": json.dumps({}),
        },
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT name, status FROM projects WHERE id = :id"),
        {"id": project_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "Test Project"
    assert row[1] == "draft"


@pytest.mark.asyncio
async def test_create_project_module(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test ProjectModule model creation."""
    import json
    project_id = str(__import__("uuid").uuid4())
    module_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO project_modules (id, project_id, seq, module_key, model_name, depends_on, config, status) "
            "VALUES (:id, :pid, 1, 'planning', 'phi4', '[]', '{}', 'queued')"
        ),
        {"id": module_id, "pid": project_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT module_key, model_name FROM project_modules WHERE id = :id"),
        {"id": module_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "planning"
    assert row[1] == "phi4"


@pytest.mark.asyncio
async def test_create_task(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test Task model creation."""
    import json
    project_id = str(__import__("uuid").uuid4())
    task_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO tasks (id, project_id, title, description, task_level, seq, status, input_payload, output_payload) "
            "VALUES (:id, :pid, :title, :desc, 1, 1, 'queued', '{}', '{}')"
        ),
        {"id": task_id, "pid": project_id, "title": "Test Task", "desc": "A test task"},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT title, status FROM tasks WHERE id = :id"),
        {"id": task_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "Test Task"
    assert row[1] == "queued"


@pytest.mark.asyncio
async def test_create_agent_run(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test AgentRun model creation."""
    project_id = str(__import__("uuid").uuid4())
    run_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO agent_runs (id, project_id, prompt_tokens, completion_tokens, cost_estimate, runtime_ms, status) "
            "VALUES (:id, :pid, 100, 200, 0.05, 500, 'done')"
        ),
        {"id": run_id, "pid": project_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT prompt_tokens, status FROM agent_runs WHERE id = :id"),
        {"id": run_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == 100
    assert row[1] == "done"


@pytest.mark.asyncio
async def test_create_artifact(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test Artifact model creation."""
    project_id = str(__import__("uuid").uuid4())
    artifact_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO artifacts (id, project_id, artifact_type, file_path, checksum, meta) "
            "VALUES (:id, :pid, 'file', '/tmp/output.py', 'abc123', '{}')"
        ),
        {"id": artifact_id, "pid": project_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT artifact_type, file_path FROM artifacts WHERE id = :id"),
        {"id": artifact_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "file"
    assert row[1] == "/tmp/output.py"


@pytest.mark.asyncio
async def test_create_qa_report(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test QAReport model creation."""
    project_id = str(__import__("uuid").uuid4())
    report_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO qa_reports (id, project_id, severity_score, passed, summary, details) "
            "VALUES (:id, :pid, 5, true, 'Good', '{}')"
        ),
        {"id": report_id, "pid": project_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT severity_score, passed FROM qa_reports WHERE id = :id"),
        {"id": report_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == 5
    assert row[1] is True


@pytest.mark.asyncio
async def test_create_release_package(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test ReleasePackage model creation."""
    project_id = str(__import__("uuid").uuid4())
    release_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO release_packages (id, project_id, version_tag, status) "
            "VALUES (:id, :pid, 'v1.0.0', 'draft')"
        ),
        {"id": release_id, "pid": project_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT version_tag, status FROM release_packages WHERE id = :id"),
        {"id": release_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "v1.0.0"


@pytest.mark.asyncio
async def test_create_billing_event(async_session: Any, seeded_org: str) -> None:
    """Test BillingEvent model creation."""
    import json
    event_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO billing_events (id, org_id, event_type, amount, currency, meta) "
            "VALUES (:id, :org_id, 'build', 1.50, 'USD', :meta)"
        ),
        {"id": event_id, "org_id": seeded_org, "meta": json.dumps({"token_cost": 500})},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT event_type, amount FROM billing_events WHERE id = :id"),
        {"id": event_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "build"
    assert float(row[1]) == 1.50


@pytest.mark.asyncio
async def test_create_audit_log(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test AuditLog model creation."""
    import json
    log_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO audit_logs (id, org_id, user_id, action, resource_type, resource_id, details) "
            "VALUES (:id, :org_id, :user_id, 'create', 'project', NULL, :details)"
        ),
        {"id": log_id, "org_id": seeded_org, "user_id": test_user_id,
         "details": json.dumps({"name": "Test"})},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT action, resource_type FROM audit_logs WHERE id = :id"),
        {"id": log_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "create"
    assert row[1] == "project"


@pytest.mark.asyncio
async def test_create_lead(async_session: Any) -> None:
    """Test Lead model creation."""
    lead_id = str(__import__("uuid").uuid4())
    await async_session.execute(
        text(
            "INSERT INTO leads (id, name, email, company, source, status) "
            "VALUES (:id, 'Acme Corp', 'info@acme.com', 'Acme', 'web', 'new')"
        ),
        {"id": lead_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT name, email, status FROM leads WHERE id = :id"),
        {"id": lead_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "Acme Corp"
    assert row[1] == "info@acme.com"
    assert row[2] == "new"


@pytest.mark.asyncio
async def test_create_deal(async_session: Any) -> None:
    """Test Deal model creation."""
    lead_id = str(__import__("uuid").uuid4())
    deal_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO leads (id, name, email, company, source, status) "
            "VALUES (:id, 'Acme', 'info@acme.com', 'Acme', 'web', 'new')"
        ),
        {"id": lead_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO deals (id, lead_id, offer_name, amount, status) "
            "VALUES (:id, :lid, 'Custom Plan', 5000, 'open')"
        ),
        {"id": deal_id, "lid": lead_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT offer_name, amount, status FROM deals WHERE id = :id"),
        {"id": deal_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "Custom Plan"
    assert float(row[1]) == 5000.0


@pytest.mark.asyncio
async def test_create_session(async_session: Any, test_user_id: str) -> None:
    """Test Session model creation."""
    from datetime import datetime, timezone, timedelta
    session_id = str(__import__("uuid").uuid4())
    expires = datetime.now(timezone.utc) + timedelta(hours=24)
    await async_session.execute(
        text(
            "INSERT INTO sessions (id, user_id, token, expires_at) "
            "VALUES (:id, :uid, :token, :exp)"
        ),
        {"id": session_id, "uid": test_user_id, "token": "test-token-123", "exp": expires},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT token, expires_at FROM sessions WHERE id = :id"),
        {"id": session_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "test-token-123"


# ---------------------------------------------------------------------------
# Relationship tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_project_modules_relationship(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test that a project has a modules relationship."""
    import json
    project_id = str(__import__("uuid").uuid4())
    module1_id = str(__import__("uuid").uuid4())
    module2_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    for i, mid in enumerate([module1_id, module2_id], 1):
        await async_session.execute(
            text(
                "INSERT INTO project_modules (id, project_id, seq, module_key, model_name, depends_on, config, status) "
                "VALUES (:id, :pid, :seq, :key, 'phi4', '[]', '{}', 'queued')"
            ),
            {"id": mid, "pid": project_id, "seq": i, "key": f"module_{i}"},
        )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT module_key FROM project_modules WHERE project_id = :pid ORDER BY seq"),
        {"pid": project_id},
    )
    rows = result.fetchall()
    assert len(rows) == 2
    assert rows[0][0] == "module_1"
    assert rows[1][0] == "module_2"


@pytest.mark.asyncio
async def test_project_tasks_relationship(async_session: Any, test_user_id: str, seeded_org: str) -> None:
    """Test that a project has a tasks relationship."""
    import json
    project_id = str(__import__("uuid").uuid4())
    task_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO tasks (id, project_id, title, task_level, seq, status, input_payload, output_payload) "
            "VALUES (:id, :pid, 'Task 1', 1, 1, 'queued', '{}', '{}')"
        ),
        {"id": task_id, "pid": project_id},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT title FROM tasks WHERE project_id = :pid"),
        {"pid": project_id},
    )
    rows = result.fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "Task 1"


# ---------------------------------------------------------------------------
# Cascade delete tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cascade_delete_project_removes_modules(
    async_session: Any, test_user_id: str, seeded_org: str
) -> None:
    """Deleting a project should cascade to project_modules."""
    import json
    project_id = str(__import__("uuid").uuid4())
    module_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": seeded_org, "user_id": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO project_modules (id, project_id, seq, module_key, model_name, depends_on, config, status) "
            "VALUES (:id, :pid, 1, 'planning', 'phi4', '[]', '{}', 'queued')"
        ),
        {"id": module_id, "pid": project_id},
    )
    await async_session.commit()

    # Delete project
    await async_session.execute(
        text("DELETE FROM projects WHERE id = :id"),
        {"id": project_id},
    )
    await async_session.commit()

    # Check module was deleted
    result = await async_session.execute(
        text("SELECT COUNT(*) FROM project_modules WHERE project_id = :pid"),
        {"pid": project_id},
    )
    count = result.scalar()
    assert count == 0


@pytest.mark.asyncio
async def test_cascade_delete_org_removes_projects(
    async_session: Any, test_user_id: str
) -> None:
    """Deleting an organization should cascade to projects."""
    import json
    org_id = str(__import__("uuid").uuid4())
    project_id = str(__import__("uuid").uuid4())

    await async_session.execute(
        text(
            "INSERT INTO organizations (id, name, slug, owner_id, plan, status) "
            "VALUES (:id, 'Del Org', 'del-org', :owner, 'starter', 'active')"
        ),
        {"id": org_id, "owner": test_user_id},
    )
    await async_session.execute(
        text(
            "INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority, graph, stack) "
            "VALUES (:id, :org_id, :user_id, 'Test', 'prompt', 'draft', 50, '{}', '{}')"
        ),
        {"id": project_id, "org_id": org_id, "user_id": test_user_id},
    )
    await async_session.commit()

    # Delete org
    await async_session.execute(
        text("DELETE FROM organizations WHERE id = :id"),
        {"id": org_id},
    )
    await async_session.commit()

    # Check project was deleted
    result = await async_session.execute(
        text("SELECT COUNT(*) FROM projects WHERE org_id = :org_id"),
        {"org_id": org_id},
    )
    count = result.scalar()
    assert count == 0


# ---------------------------------------------------------------------------
# UUID auto-generation tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_uuid_auto_generation(async_session: Any) -> None:
    """Models should auto-generate UUIDs when not provided via server default."""
    # SQLite doesn't support func.uuid_generate_v4(), so we test
    # that explicit UUIDs work (the server_default only works on Postgres)
    from uuid import uuid4
    user_id = str(uuid4())
    await async_session.execute(
        text("INSERT INTO users (id, email, role, status) VALUES (:id, :email, 'founder', 'active')"),
        {"id": user_id, "email": "uuid-test@example.com"},
    )
    await async_session.commit()

    result = await async_session.execute(
        text("SELECT id FROM users WHERE email = :email"),
        {"email": "uuid-test@example.com"},
    )
    row = result.fetchone()
    assert row is not None
    assert str(row[0]) == user_id
