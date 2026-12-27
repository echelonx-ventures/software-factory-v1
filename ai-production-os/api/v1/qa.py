"""
QA API v1 for AI Production OS.

Provides endpoints for retrieving, triggering, and summarizing QA reports.

Routes:
- GET  /api/v1/qa/projects/{id}     - get QA report for a project
- POST /api/v1/qa/projects/{id}     - trigger a QA run
- GET  /api/v1/qa/projects/{id}/history - QA report history
- GET  /api/v1/qa/summary          - aggregate QA across all projects
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from core.database import get_db_session
from core.rbac import verify_project_access
from core.qa_engine import generate_report

# Projects of the organizations a user belongs to
VISIBLE_PROJECTS = (
    "project_id IN (SELECT p.id FROM projects p "
    "JOIN org_members om ON om.org_id = p.org_id WHERE om.user_id = :uid) "
)

router = APIRouter(prefix="/qa", tags=["v1-qa"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class QAReportResponse(BaseModel):
    """QA report for a project."""

    report_id: str = Field(..., description="Report UUID")
    project_id: str = Field(..., description="Project UUID")
    severity_score: float = Field(..., description="Severity score (0-10)")
    passed: bool = Field(..., description="Whether the project passed QA")
    summary: str = Field(..., description="Human-readable summary")
    details: Optional[Dict[str, Any]] = Field(None, description="Detailed results")
    created_at: str = Field(..., description="Report timestamp (ISO 8601)")


class TriggerQAResponse(BaseModel):
    """Response when triggering a QA run."""

    triggered: bool = Field(True, description="Whether the QA run was triggered")
    report_id: Optional[str] = Field(None, description="Generated report ID")
    overall_passed: bool = Field(..., description="Overall pass/fail")
    severity_score: float = Field(..., description="Severity score")
    summary: str = Field(..., description="QA summary")


class QAHistoryEntry(BaseModel):
    """Single QA history entry."""

    report_id: str
    severity_score: float
    passed: bool
    summary: str
    created_at: str


class QAHistoryResponse(BaseModel):
    """QA history for a project."""

    project_id: str
    reports: List[QAHistoryEntry]


class QATrendEntry(BaseModel):
    """Daily QA trend entry."""

    date: str
    reports: int
    avg_severity: float
    passing: int


class QASummaryResponse(BaseModel):
    """Aggregate QA summary across all projects."""

    total_projects_with_reports: int
    passing: int
    failing: int
    average_severity_score: float
    trends: List[QATrendEntry]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/projects/{project_id}", response_model=QAReportResponse)
async def get_qa_report_v1(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> QAReportResponse:
    """
    Retrieve the latest QA report for a project.

    Returns the most recent QA analysis including severity score,
    pass/fail status, and detailed results.
    """
    await verify_project_access(session, user["user_id"], project_id, minimum_role="viewer")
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

    return QAReportResponse(
        report_id=str(row[0]),
        project_id=str(row[1]),
        severity_score=row[2],
        passed=row[3],
        summary=row[4],
        details=row[5],
        created_at=str(row[6]),
    )


@router.post("/projects/{project_id}", response_model=TriggerQAResponse)
async def trigger_qa_run_v1(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> TriggerQAResponse:
    """
    Trigger a full QA analysis run for the project.

    Runs all configured QA checks against the project and generates
    a comprehensive report with severity scoring.
    """
    await verify_project_access(session, user["user_id"], project_id, minimum_role="member")
    try:
        report = await generate_report(project_id, session)
        return TriggerQAResponse(
            triggered=True,
            report_id=report.get("report_id"),
            overall_passed=report["overall_passed"],
            severity_score=report["severity_score"],
            summary=report["summary"],
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail="QA run failed")


@router.get("/projects/{project_id}/history", response_model=QAHistoryResponse)
async def get_qa_history_v1(
    project_id: str,
    limit: int = Query(20, ge=1, le=100, description="Max history entries"),
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> QAHistoryResponse:
    """
    Retrieve historical QA reports for a project.

    Returns a timeline of past QA runs, showing severity scores
    and pass/fail status over time.
    """
    await verify_project_access(session, user["user_id"], project_id, minimum_role="viewer")
    result = await session.execute(
        text(
            "SELECT id, project_id, severity_score, passed, summary, created_at "
            "FROM qa_reports WHERE project_id = :pid ORDER BY created_at DESC LIMIT :lim"
        ),
        {"pid": project_id, "lim": limit},
    )
    rows = result.fetchall()
    return QAHistoryResponse(
        project_id=project_id,
        reports=[
            QAHistoryEntry(
                report_id=str(row[0]),
                severity_score=row[2],
                passed=row[3],
                summary=row[4],
                created_at=str(row[5]),
            )
            for row in rows
        ],
    )


@router.get("/summary", response_model=QASummaryResponse)
async def get_qa_summary_v1(
    session: AsyncSession = Depends(get_db_session),
    user: dict = Depends(get_current_user),
) -> QASummaryResponse:
    """
    Aggregate QA statistics across the caller's projects.

    Returns overall pass/fail counts, average severity score,
    and daily trends for the last 30 days.
    """
    latest = await session.execute(
        text(
            "SELECT DISTINCT ON (project_id) project_id, severity_score, passed, created_at "
            "FROM qa_reports WHERE " + VISIBLE_PROJECTS + "ORDER BY project_id, created_at DESC"
        ),
        {"uid": user["user_id"]},
    )
    rows = latest.fetchall()

    total_projects = len(rows)
    passing = sum(1 for r in rows if r[2])
    failing = total_projects - passing
    avg_severity = sum(r[1] for r in rows) / max(total_projects, 1)

    trend = await session.execute(
        text(
            "SELECT DATE(created_at) as day, COUNT(*) as reports, "
            "AVG(severity_score) as avg_severity, "
            "SUM(CASE WHEN passed THEN 1 ELSE 0 END) as passing "
            "FROM qa_reports "
            "WHERE created_at >= NOW() - INTERVAL '30 days' AND " + VISIBLE_PROJECTS +
            "GROUP BY DATE(created_at) ORDER BY day DESC"
        ),
        {"uid": user["user_id"]},
    )
    trend_rows = trend.fetchall()

    return QASummaryResponse(
        total_projects_with_reports=total_projects,
        passing=passing,
        failing=failing,
        average_severity_score=round(avg_severity, 2),
        trends=[
            QATrendEntry(
                date=str(r[0]),
                reports=r[1],
                avg_severity=round(float(r[2]), 2),
                passing=r[3],
            )
            for r in trend_rows
        ],
    )
