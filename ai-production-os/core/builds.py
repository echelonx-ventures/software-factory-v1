"""
Project builds: start one, report its progress, package its output.

The API records a build and queues it in Redis. The worker
(``workers/project_builder.py``) generates the files and writes progress,
artifacts and the QA report back to PostgreSQL.

Project status: draft -> queued -> building -> done | failed
"""

from __future__ import annotations

import io
import json
import os
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import redis.asyncio as aioredis
import structlog
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.billing import check_quota, record_build
from core import email_confirmation
from core.config_store import load_providers
from core.webhooks import fire_event

logger = structlog.get_logger("builds")

OUTPUTS_DIR = Path(os.getenv("OUTPUTS_DIR", "/tmp/ai-os-outputs"))

# Must match workers/distributed_queue.py
QUEUE_KEY = os.getenv("REDIS_QUEUE_KEY", "worker:job_queue")

# Must match STEPS in workers/project_builder.py
BUILD_STEPS = ("planning", "database", "backend", "frontend", "qa", "release")


def _redis_url() -> str:
    url = os.getenv("REDIS_URL")
    if url:
        return url
    password = os.getenv("REDIS_PASSWORD", "")
    auth = f":{password}@" if password else ""
    return f"redis://{auth}{os.getenv('REDIS_HOST', 'localhost')}:{os.getenv('REDIS_PORT', '6379')}/0"


async def _enqueue(job: Dict[str, Any]) -> None:
    client = aioredis.from_url(_redis_url(), socket_connect_timeout=3, socket_timeout=5)
    try:
        await client.lpush(QUEUE_KEY, json.dumps(job))
    finally:
        await client.aclose()


async def start_build(
    session: AsyncSession, user_id: str, project_id: str
) -> Dict[str, Any]:
    """
    Queue a build of the project. The caller must have checked access.

    Raises 403 (email not confirmed), 404 (no project), 409 (already building), 429 (quota used up) or
    503 (queue unreachable; the project is left as it was).
    """
    await email_confirmation.require(session, user_id)
    pid = uuid.UUID(project_id)
    row = (
        await session.execute(
            text("SELECT org_id, status FROM projects WHERE id = :pid AND status <> 'deleted'"),
            {"pid": pid},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")
    org_id, previous_status = str(row[0]), row[1]

    # Serialize builds per organization so parallel requests can't pass the quota
    await session.execute(
        text("SELECT 1 FROM organizations WHERE id = :oid FOR UPDATE"),
        {"oid": uuid.UUID(org_id)},
    )
    for resource in ("builds", "tokens"):
        quota = await check_quota(session, org_id, resource=resource)
        if not quota["allowed"]:
            raise HTTPException(
                status_code=429,
                detail=f"Your plan's {resource} for this month are used up ({quota['used']} of {quota['limit']})",
            )
    if not await load_providers(session, "ai"):
        raise HTTPException(status_code=503, detail="Builds are not available yet: no AI provider is set up")

    build_id = uuid.uuid4()
    claimed = (
        await session.execute(
            text(
                "UPDATE projects SET status = 'queued', build_id = :bid, build_error = NULL, "
                "build_started_at = NULL, build_finished_at = NULL, build_heartbeat_at = NOW() "
                "WHERE id = :pid AND status NOT IN ('queued', 'building', 'deleted') "
                "RETURNING id"
            ),
            {"pid": pid, "bid": build_id},
        )
    ).fetchone()
    if claimed is None:
        raise HTTPException(status_code=409, detail="Project is already building")

    await session.execute(
        text("DELETE FROM project_modules WHERE project_id = :pid"), {"pid": pid}
    )
    for seq, step in enumerate(BUILD_STEPS, start=1):
        await session.execute(
            text(
                "INSERT INTO project_modules (project_id, seq, module_key, model_name, status) "
                "VALUES (:pid, :seq, :step, '', 'queued')"
            ),
            {"pid": pid, "seq": seq, "step": step},
        )

    # Counts against the quota now; the worker fills in real usage when the
    # build finishes, or removes the event if the build fails.
    event_id = await record_build(
        session, org_id, token_cost=0, build_duration_ms=0, project_id=project_id
    )
    await session.execute(
        text(
            "INSERT INTO audit_logs (org_id, user_id, action, resource_type, resource_id, details) "
            "VALUES (:oid, :uid, 'build_triggered', 'project', :pid, :details)"
        ),
        {
            "oid": uuid.UUID(org_id),
            "uid": uuid.UUID(user_id),
            "pid": pid,
            "details": json.dumps({"build_id": str(build_id)}),
        },
    )
    await session.commit()

    try:
        await _enqueue(
            {
                "type": "project_build",
                "id": str(build_id),
                "project_id": project_id,
                "billing_event_id": event_id,
            }
        )
    except Exception as exc:
        logger.error("build_enqueue_failed", project_id=project_id, error=str(exc))
        await session.execute(
            text(
                "UPDATE projects SET status = :status, build_heartbeat_at = NULL "
                "WHERE id = :pid AND build_id = :bid"
            ),
            {"status": previous_status, "pid": pid, "bid": build_id},
        )
        await session.execute(
            text("DELETE FROM billing_events WHERE id = :eid"), {"eid": uuid.UUID(event_id)}
        )
        await session.commit()
        raise HTTPException(
            status_code=503,
            detail="The build service is unavailable. Please try again in a few minutes.",
        ) from exc

    await fire_event(
        session,
        "build.started",
        {"project_id": project_id, "org_id": org_id, "build_id": str(build_id)},
        org_id=org_id,
    )
    return {
        "ok": True,
        "project_id": project_id,
        "build_id": str(build_id),
        "status": "queued",
    }


async def get_build_status(session: AsyncSession, project_id: str) -> Dict[str, Any]:
    """Status, per-step progress and QA result of the project's latest build."""
    pid = uuid.UUID(project_id)
    project = (
        await session.execute(
            text(
                "SELECT status, build_error, build_started_at, build_finished_at "
                "FROM projects WHERE id = :pid"
            ),
            {"pid": pid},
        )
    ).fetchone()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    modules = [
        {"module": row[0], "status": row[1], "duration_ms": (row[2] or {}).get("duration_ms")}
        for row in (
            await session.execute(
                text(
                    "SELECT module_key, status, config FROM project_modules "
                    "WHERE project_id = :pid ORDER BY seq"
                ),
                {"pid": pid},
            )
        ).fetchall()
    ]
    completed = sum(m["status"] == "done" for m in modules)
    current = next((m["module"] for m in modules if m["status"] == "building"), None)

    qa: Optional[Dict[str, Any]] = None
    report = (
        await session.execute(
            text(
                "SELECT passed, summary, details FROM qa_reports "
                "WHERE project_id = :pid ORDER BY created_at DESC LIMIT 1"
            ),
            {"pid": pid},
        )
    ).fetchone()
    if report is not None:
        qa = {
            "passed": report[0],
            "summary": report[1],
            "checks": (report[2] or {}).get("checks", []),
        }

    return {
        "project_id": project_id,
        "status": project[0],
        "error": project[1],
        "current_module": current,
        "progress_percent": round(completed / len(modules) * 100, 1) if modules else 0.0,
        "started_at": project[2].isoformat() if project[2] else None,
        "finished_at": project[3].isoformat() if project[3] else None,
        "total_modules": len(modules),
        "completed_modules": completed,
        "modules": modules,
        "qa": qa,
    }


async def build_zip(session: AsyncSession, project_id: str) -> tuple[bytes, str]:
    """Return ``(zip_bytes, filename)`` for the project's latest successful build."""
    pid = uuid.UUID(project_id)
    name = (
        await session.execute(text("SELECT name FROM projects WHERE id = :pid"), {"pid": pid})
    ).scalar()
    rows = (
        await session.execute(
            text("SELECT file_path, meta FROM artifacts WHERE project_id = :pid ORDER BY file_path"),
            {"pid": pid},
        )
    ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="This project has no finished build yet")

    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "project"
    root = OUTPUTS_DIR.resolve()
    buffer = io.BytesIO()
    missing: List[str] = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path, meta in rows:
            resolved = (root / file_path).resolve()
            relative = (meta or {}).get("path") or Path(file_path).name
            if not resolved.is_relative_to(root) or ".." in Path(relative).parts:
                logger.warning("path_traversal_attempt", path=file_path, project_id=project_id)
                continue
            if not resolved.is_file():
                missing.append(relative)
                continue
            zf.write(resolved, arcname=f"{slug}/{relative}")
    if missing:
        # An incomplete package must not look like a good one
        logger.error("artifact_files_missing", project_id=project_id, files=missing)
        raise HTTPException(
            status_code=410, detail="The build files are no longer stored. Please rebuild the project."
        )
    return buffer.getvalue(), f"{slug}.zip"
