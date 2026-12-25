"""
Cost tracking for LLM usage.

Records token consumption per job per model and writes billing events to
PostgreSQL.  Supports configurable model pricing.

Cost table (per 1K tokens):
    phi4              : $0.0001
    codestral         : $0.0002
    qwen3-coder-next  : $0.00015
    deepseek-coder    : $0.0001
    llama3            : $0.00005
"""

import json
import os
import time
from decimal import Decimal
from typing import Any, Optional

import structlog

logger = structlog.get_logger("worker.cost_tracker")

# ---------------------------------------------------------------------------
# Model pricing (per 1K tokens)
# ---------------------------------------------------------------------------

MODEL_PRICING = {
    "phi4": Decimal("0.0001"),
    "codestral": Decimal("0.0002"),
    "qwen3-coder-next": Decimal("0.00015"),
    "deepseek-coder": Decimal("0.0001"),
    "llama3": Decimal("0.00005"),
    # Derive base name for variants (e.g. "llama3:8b" -> "llama3")
}

DATABASE_URL = os.getenv("DATABASE_URL", "")
BILLING_TABLE = os.getenv("BILLING_TABLE", "billing_events")

# ---------------------------------------------------------------------------
# PostgreSQL helper (lazy connection)
# ---------------------------------------------------------------------------

_pg_pool = None


def _get_pg_conn():
    """Return a psycopg2 connection (lazy, pooled)."""
    global _pg_pool
    if _pg_pool is None:
        if not DATABASE_URL:
            return None
        try:
            import psycopg2
            _pg_pool = psycopg2.connect(DATABASE_URL)
            _create_table()
        except Exception as exc:
            logger.warning("pg_conn_failed", error=str(exc))
            return None
    return _pg_pool


def _create_table() -> None:
    """Create the billing_events table if it does not exist."""
    conn = _get_pg_conn()
    if conn is None:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS {BILLING_TABLE} (
                    id          SERIAL PRIMARY KEY,
                    job_id      TEXT NOT NULL,
                    project_id  TEXT,
                    model       TEXT NOT NULL,
                    prompt_tokens   INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens    INTEGER NOT NULL DEFAULT 0,
                    cost_usd      NUMERIC(12, 8) NOT NULL DEFAULT 0,
                    duration_ms   INTEGER NOT NULL DEFAULT 0,
                    created_at    TIMESTAMP NOT NULL DEFAULT now()
                );
                CREATE INDEX IF NOT EXISTS idx_billing_job_id
                    ON {BILLING_TABLE} (job_id);
                CREATE INDEX IF NOT EXISTS idx_billing_project_id
                    ON {BILLING_TABLE} (project_id);
            """)
            conn.commit()
    except Exception as exc:
        logger.warning("billing_table_create_failed", error=str(exc))


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

def _resolve_model_price(model: str) -> Decimal:
    """Look up price per 1K tokens, stripping variant suffixes like ':8b'."""
    base = model.split(":")[0]
    return MODEL_PRICING.get(base, Decimal("0.0001"))  # default fallback


def compute_cost(model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
    """
    Return total cost in USD.
    price is per 1K tokens, so: price * total_tokens / 1000
    """
    price_per_k = _resolve_model_price(model)
    total = prompt_tokens + completion_tokens
    return price_per_k * Decimal(total) / Decimal(1000)


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------

# In-memory accumulation (flushed to PG on record_usage)
_job_costs: dict[str, Decimal] = {}
_project_costs: dict[str, Decimal] = {}


def record_usage(
    job_id: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    duration_ms: int = 0,
    project_id: Optional[str] = None,
) -> Decimal:
    """
    Record token usage for a single model call.  Writes to PG and returns
    the computed cost.
    """
    cost = compute_cost(model, prompt_tokens, completion_tokens)

    _job_costs[job_id] = _job_costs.get(job_id, Decimal(0)) + cost
    if project_id:
        _project_costs[project_id] = _project_costs.get(project_id, Decimal(0)) + cost

    # Persist to PostgreSQL
    conn = _get_pg_conn()
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO {BILLING_TABLE}
                        (job_id, project_id, model, prompt_tokens,
                         completion_tokens, total_tokens, cost_usd, duration_ms)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        job_id,
                        project_id,
                        model,
                        prompt_tokens,
                        completion_tokens,
                        prompt_tokens + completion_tokens,
                        str(cost),
                        duration_ms,
                    ),
                )
                conn.commit()
        except Exception as exc:
            logger.warning("billing_write_failed", job_id=job_id, error=str(exc))

    logger.info(
        "token_usage_recorded",
        job_id=job_id,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=str(cost),
        duration_ms=duration_ms,
    )
    return cost


def get_job_cost(job_id: str) -> Decimal:
    """Return total cost accumulated for a job (in-memory cache)."""
    return _job_costs.get(job_id, Decimal(0))


def get_project_cost(project_id: str) -> Decimal:
    """Return total cost accumulated for a project (in-memory cache)."""
    return _project_costs.get(project_id, Decimal(0))


def get_all_job_costs() -> dict[str, str]:
    """Return a copy of all job costs as string-serialisable dict."""
    return {jid: str(cost) for jid, cost in _job_costs.items()}


def get_all_project_costs() -> dict[str, str]:
    """Return a copy of all project costs as string-serialisable dict."""
    return {pid: str(cost) for pid, cost in _project_costs.items()}


def reset_in_memory() -> None:
    """Clear in-memory accumulators (useful for testing)."""
    _job_costs.clear()
    _project_costs.clear()
