"""
QA Reports API for AI Production OS.

Provides endpoints for retrieving and triggering QA runs for projects.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.qa_engine import generate_report
from core.query_cache import invalidate_qa_report

router = APIRouter(prefix="/projects", tags=["qa-reports"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# GET /projects/{id}/qa - Get QA report for a project
# ---------------------------------------------------------------------------

@router.get("/{project_id}/qa")
async def get_qa_report(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Retrieve the latest QA report for a project."""
    result = await session.execute(
        text(
            "SELECT id, project_id, severity_score, passed, summary, details, created_at "
            "FROM qa_reports WHERE project_id = :pid ORDER BY created_at DESC LIMIT 1"
        ),
        {"pid": project_id},
    )
    row = result.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="No QA report found for this project")

    return {
        "report_id": str(row[0]),
        "project_id": str(row[1]),
        "severity_score": row[2],
        "passed": row[3],
        "summary": row[4],
        "details": row[5],
        "created_at": str(row[6]),
    }


# ---------------------------------------------------------------------------
# POST /projects/{id}/qa - Trigger a QA run
# ---------------------------------------------------------------------------

@router.post("/{project_id}/qa")
async def trigger_qa_run(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Trigger a full QA analysis run for the project."""
    try:
        report = await generate_report(project_id, session)

        # Invalidate QA report cache for this project
        invalidate_qa_report(project_id)

        return {
            "triggered": True,
            "report_id": report.get("report_id"),
            "overall_passed": report["overall_passed"],
            "severity_score": report["severity_score"],
            "summary": report["summary"],
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"QA run failed: {str(exc)}")


# ---------------------------------------------------------------------------
# GET /projects/{id}/qa/history - Get QA history for a project
# ---------------------------------------------------------------------------

@router.get("/{project_id}/qa/history")
async def get_qa_history(
    project_id: str,
    limit: int = 20,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Retrieve historical QA reports for a project."""
    result = await session.execute(
        text(
            "SELECT id, project_id, severity_score, passed, summary, created_at "
            "FROM qa_reports WHERE project_id = :pid ORDER BY created_at DESC LIMIT :lim"
        ),
        {"pid": project_id, "lim": limit},
    )
    rows = result.fetchall()
    return {
        "project_id": project_id,
        "reports": [
            {
                "report_id": str(row[0]),
                "severity_score": row[2],
                "passed": row[3],
                "summary": row[4],
                "created_at": str(row[5]),
            }
            for row in rows
        ],
    }


# ---------------------------------------------------------------------------
# GET /qa/summary - Aggregate QA across all projects
# ---------------------------------------------------------------------------

@router.get("/../../qa/summary")
async def get_qa_summary(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
):
    """Aggregate QA statistics across all projects."""
    # Latest report per project
    latest = await session.execute(
        text(
            "SELECT DISTINCT ON (project_id) project_id, severity_score, passed, created_at "
            "FROM qa_reports ORDER BY project_id, created_at DESC"
        )
    )
    rows = latest.fetchall()

    total_projects = len(rows)
    passing = sum(1 for r in rows if r[2])
    failing = total_projects - passing
    avg_severity = sum(r[1] for r in rows) / max(total_projects, 1)

    # Historical trend
    trend = await session.execute(
        text(
            "SELECT DATE(created_at) as day, COUNT(*) as reports, "
            "AVG(severity_score) as avg_severity, "
            "SUM(CASE WHEN passed THEN 1 ELSE 0 END) as passing "
            "FROM qa_reports "
            "WHERE created_at >= NOW() - INTERVAL '30 days' "
            "GROUP BY DATE(created_at) ORDER BY day DESC"
        )
    )
    trend_rows = trend.fetchall()

    return {
        "total_projects_with_reports": total_projects,
        "passing": passing,
        "failing": failing,
        "average_severity_score": round(avg_severity, 2),
        "trends": [
            {
                "date": str(r[0]),
                "reports": r[1],
                "avg_severity": round(float(r[2]), 2),
                "passing": r[3],
            }
            for r in trend_rows
        ],
    }
