"""
Worker execution engine.

Combines distributed queue polling, model caching, cost tracking, retry
with exponential backoff, model validation, input length limits, subprocess
timeout, structured logging, and graceful error handling.

Used by the worker pool to execute individual jobs.
"""

import json
import os
import subprocess
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Optional

import structlog

logger = structlog.get_logger("worker.engine")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE = os.path.expanduser(os.getenv("WORKER_BASE", "~/projects/software-factory-v1"))
OUTPUTS_DIR = os.path.join(BASE, os.getenv("OUTPUTS_DIR", "outputs"))
LOG_DIR = os.path.join(BASE, os.getenv("LOG_DIR", "logs"))

MODEL_TIMEOUT = int(os.getenv("MODEL_TIMEOUT", "240"))  # seconds per model call
MAX_PROMPT_CHARS = int(os.getenv("MAX_PROMPT_CHARS", "5000"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))

# Whitelist of allowed models
ALLOWED_MODELS = set(
    (os.getenv("ALLOWED_MODELS", "llama3:8b,phi4,codestral,qwen3-coder-next,deepseek-coder,llama3")
     .split(","))
)

FAST_PLANNER = os.getenv("FAST_PLANNER", "llama3:8b")
FALLBACK = os.getenv("FALLBACK", "llama3:8b")

os.makedirs(OUTPUTS_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# ---------------------------------------------------------------------------
# Structured logging helpers
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _shorten(text: str, max_chars: int = MAX_PROMPT_CHARS) -> str:
    """Truncate long prompts to the configured limit."""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars // 2] + "\n...[prompt trimmed]...\n" + text[-(max_chars // 2):]


def _safe_name(s: str) -> str:
    """Sanitise a string to alphanumerics plus hyphens/underscores."""
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s.lower())


def _file_ext(module: str) -> str:
    if module == "database":
        return "sql"
    return "md"

# ---------------------------------------------------------------------------
# Prompts (preserved from original worker.py)
# ---------------------------------------------------------------------------

def _module_prompt(module: str, project: str, root: str) -> str:
    root = _shorten(root)
    prompts = {
        "planner": f"Create concise build roadmap for {project}.\n{root}",
        "database": f"Create PostgreSQL schema for {project}.",
        "backend": f"Create backend API plan for {project}.",
        "frontend": f"Create frontend UI pages for {project}.",
        "payments": f"Create payment architecture for {project}.",
        "notifications": f"Create notification flows for {project}.",
        "qa": f"Audit project risks for {project}.",
        "deploy": f"Create deployment checklist for {project}.",
    }
    return prompts.get(module, f"Build {module} for {project}")

# ---------------------------------------------------------------------------
# Model routing
# ---------------------------------------------------------------------------

def _choose_model(item: dict) -> str:
    """Select the model to use for a given job item."""
    module = item.get("module", "")
    requested = item.get("model", "")

    if module == "planner":
        if item.get("lock_model") is True:
            return requested or FAST_PLANNER
        return FAST_PLANNER

    return requested or FALLBACK

# ---------------------------------------------------------------------------
# Model execution with caching and cost tracking
# ---------------------------------------------------------------------------

def _validate_model(model: str) -> bool:
    """Check if the model is on the allowed whitelist."""
    base = model.split(":")[0]
    if model in ALLOWED_MODELS:
        return True
    if base in ALLOWED_MODELS:
        return True
    return False


def run_model(model: str, prompt: str) -> str:
    """
    Execute the LLM model with caching, cost tracking, and timeout.

    Returns the model output string.
    """
    # Validate model before subprocess call
    if not _validate_model(model):
        logger.warning(
            "model_not_allowed",
            model=model,
            allowed=list(ALLOWED_MODELS),
        )
        # Try fallback
        if model != FALLBACK and _validate_model(FALLBACK):
            model = FALLBACK
        else:
            raise ValueError(
                f"Model '{model}' is not in the allowed list: {ALLOWED_MODELS}"
            )

    # Check cache first
    from workers.model_cache import cache_get, cache_set
    cached = cache_get(model, prompt)
    if cached is not None:
        logger.info("llm_cache_hit", model=model)
        return cached

    # Execute via subprocess with timeout
    start_time = time.perf_counter()
    try:
        result = subprocess.run(
            ["ollama", "run", model, prompt],
            capture_output=True,
            text=True,
            timeout=MODEL_TIMEOUT,
        )
        duration_ms = int((time.perf_counter() - start_time) * 1000)

        out = (result.stdout or "").strip()
        if not out:
            raise RuntimeError("model returned empty output")

        # Estimate tokens (rough heuristic: ~4 chars per token)
        prompt_tokens = max(1, len(prompt) // 4)
        completion_tokens = max(1, len(out) // 4)

        # Record cost
        from workers.cost_tracker import record_usage
        record_usage(
            job_id="current",  # updated by caller context
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            duration_ms=duration_ms,
        )

        # Cache the response
        cache_set(model, prompt, out)

        logger.info(
            "model_success",
            model=model,
            duration_ms=duration_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        return out

    except subprocess.TimeoutExpired:
        duration_ms = int((time.perf_counter() - start_time) * 1000)
        logger.error(
            "model_timeout",
            model=model,
            timeout=MODEL_TIMEOUT,
            duration_ms=duration_ms,
        )
        raise

    except Exception as exc:
        duration_ms = int((time.perf_counter() - start_time) * 1000)
        logger.error(
            "model_error",
            model=model,
            error=str(exc),
            duration_ms=duration_ms,
        )
        raise

# ---------------------------------------------------------------------------
# Job execution
# ---------------------------------------------------------------------------

def run_module(item: dict, project_name: str, prompt: str) -> dict:
    """
    Run a single module within a job.

    Returns:
        dict with keys: module, model, file_path, status, output
    """
    module = item["module"]
    model = _choose_model(item)

    if not _validate_model(model):
        logger.warning(
            "model_fallback",
            original_model=model,
            fallback=FALLBACK,
        )
        model = FALLBACK

    full_prompt = _module_prompt(module, project_name, prompt)

    try:
        output = run_model(model, full_prompt)
        return {
            "module": module,
            "model": model,
            "status": "success",
            "output": output,
        }
    except Exception as exc:
        # Try fallback model once
        if model != FALLBACK and _validate_model(FALLBACK):
            logger.info(
                "module_fallback_model",
                module=module,
                failed_model=model,
                fallback_model=FALLBACK,
            )
            try:
                output = run_model(FALLBACK, full_prompt)
                return {
                    "module": module,
                    "model": FALLBACK,
                    "status": "success_fallback",
                    "output": output,
                }
            except Exception:
                pass

        return {
            "module": module,
            "model": model,
            "status": "failed",
            "error": str(exc),
        }


def run_job(job: dict, job_dir: str) -> dict:
    """
    Execute an entire job (multiple modules).

    Args:
        job: Job dict with keys: id, project_name, prompt, jobs (list)
        job_dir: Directory to write output files

    Returns:
        Final job dict with status, outputs, started_at, finished_at
    """
    import os as _os

    job_id = job["id"]
    job.setdefault("status", "running")
    job["started_at"] = now_iso()
    job_dir = _os.path.join(OUTPUTS_DIR, job_id)
    _os.makedirs(job_dir, exist_ok=True)

    output_files = []
    all_success = True

    logger.info(
        "job_start",
        job_id=job_id,
        project=job.get("project_name", "unknown"),
        module_count=len(job.get("jobs", [])),
    )

    try:
        rows = sorted(job.get("jobs", []), key=lambda x: x.get("seq", 0))

        for row in rows:
            if not row.get("enabled", True):
                continue

            module = row["module"]
            job["current_module"] = module
            job["current_model"] = _choose_model(row)

            logger.info(
                "module_start",
                job_id=job_id,
                module=module,
                model=job["current_model"],
                seq=row.get("seq", 0),
            )

            result = run_module(row, job.get("project_name", ""), job.get("prompt", ""))

            if result["status"].startswith("failed"):
                all_success = False
                logger.error(
                    "module_failed",
                    job_id=job_id,
                    module=module,
                    error=result.get("error", "unknown"),
                )
                continue

            # Write output file
            fname = f'{row.get("seq", 0):02d}_{_safe_name(module)}.{_file_ext(module)}'
            fpath = _os.path.join(job_dir, fname)
            with open(fpath, "w") as f:
                f.write(result.get("output", ""))

            output_files.append(fname)
            job["current_model"] = result["model"]

            logger.info(
                "module_complete",
                job_id=job_id,
                module=module,
                model=result["model"],
                output_file=fname,
            )

        job["status"] = "done" if all_success else "partial"
        job["finished_at"] = now_iso()
        job["outputs"] = output_files

        logger.info(
            "job_complete",
            job_id=job_id,
            status=job["status"],
            output_count=len(output_files),
        )

    except Exception as exc:
        job["status"] = "failed"
        job["finished_at"] = now_iso()
        job["error"] = str(exc)
        logger.error(
            "job_failed",
            job_id=job_id,
            error=str(exc),
            traceback=traceback.format_exc(),
        )

    return job

# ---------------------------------------------------------------------------
# Retry with exponential backoff
# ---------------------------------------------------------------------------

def run_job_with_retry(job: dict, job_dir: str) -> dict:
    """
    Execute a job with exponential backoff retry.

    Retry delays: 1s, 2s, 4s, ... (max MAX_RETRIES attempts).
    """
    last_result = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = run_job(job, job_dir)
            if result["status"] in ("done", "partial"):
                return result
            last_result = result
        except Exception as exc:
            logger.warning(
                "job_attempt_failed",
                job_id=job.get("id", "?"),
                attempt=attempt,
                error=str(exc),
            )
            last_result = {
                "id": job.get("id", ""),
                "status": "failed",
                "error": str(exc),
            }

        if attempt < MAX_RETRIES:
            delay = 2 ** (attempt - 1)  # 1, 2, 4, ...
            logger.info(
                "retrying_job",
                job_id=job.get("id", "?"),
                attempt=attempt + 1,
                delay_seconds=delay,
            )
            time.sleep(delay)

    # All retries exhausted
    if last_result is None:
        last_result = {
            "id": job.get("id", ""),
            "status": "failed",
            "error": "all retry attempts exhausted",
        }
    return last_result
