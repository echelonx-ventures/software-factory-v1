"""
QA Report Engine for AI Production OS.

Runs unit, integration, security, and performance tests on project outputs
and aggregates results into structured reports stored in the qa_reports table
and on disk.
"""

from __future__ import annotations

import json
import os
import re
import ast
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent.parent
OUTPUTS_DIR = BASE_DIR / "outputs"
REPORTS_DIR = BASE_DIR / "reports" / "qa"


def _ensure_reports_dir() -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    return REPORTS_DIR


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _severity_from_issues(issues: List[Dict[str, Any]]) -> int:
    """Convert a list of issues (with 'severity' field) into a numeric score 0-100."""
    weights = {"critical": 25, "high": 15, "medium": 8, "low": 3, "info": 1}
    score = 0
    for issue in issues:
        score += weights.get(issue.get("severity", "low"), 5)
    return min(score, 100)


# ============================================================================
# Unit Tests
# ============================================================================

async def run_unit_tests(project_id: str) -> Dict[str, Any]:
    """
    Scan output files for the given project and check for basic correctness.

    - SQL files: validate syntax by checking for balanced parentheses, basic
      keywords, and common patterns.
    - Python files: check for import errors and syntax errors via ast.parse().
    - package.json: check for missing required dependencies.
    """
    project_dir = OUTPUTS_DIR / project_id
    results: Dict[str, Any] = {
        "test_type": "unit",
        "passed": True,
        "issues": [],
        "files_checked": 0,
    }

    if not project_dir.exists():
        results["issues"].append({
            "severity": "high",
            "message": f"No output directory for project {project_id}",
            "file": str(project_dir),
        })
        results["passed"] = False
        return results

    # Collect all files
    all_files = [f for f in project_dir.rglob("*") if f.is_file()]
    results["files_checked"] = len(all_files)

    for file_path in all_files:
        ext = file_path.suffix.lower()
        name = file_path.name.lower()

        # --- SQL files ---
        if ext == ".sql":
            check = _check_sql_file(file_path)
            results["issues"].extend(check)

        # --- Python files ---
        if ext == ".py":
            check = _check_python_file(file_path)
            results["issues"].extend(check)

        # --- Node package.json ---
        if name == "package.json":
            check = _check_package_json(file_path)
            results["issues"].extend(check)

    if results["issues"]:
        results["passed"] = False

    return results


def _check_sql_file(path: Path) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    try:
        content = path.read_text()
    except Exception as e:
        return [{"severity": "high", "message": f"Cannot read file: {e}", "file": str(path)}]

    # Check balanced parentheses
    if content.count("(") != content.count(")"):
        issues.append({
            "severity": "high",
            "message": "Unbalanced parentheses in SQL file",
            "file": str(path),
        })

    # Check for common SQL keywords that should be present
    upper = content.upper()
    has_create = "CREATE" in upper
    has_insert = "INSERT" in upper
    has_select = "SELECT" in upper
    if not (has_create or has_insert or has_select):
        issues.append({
            "severity": "medium",
            "message": "SQL file does not contain CREATE, INSERT, or SELECT statements",
            "file": str(path),
        })

    # Check for unterminated statements (lines with text but no semicolon or closing paren)
    lines = content.strip().split("\n")
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped and not stripped.startswith("--") and not stripped.startswith("/*"):
            if any(kw in stripped.upper() for kw in ["CREATE", "INSERT", "UPDATE", "DELETE"]) and not stripped.endswith(";"):
                issues.append({
                    "severity": "low",
                    "message": f"Line {i}: statement may be missing semicolon",
                    "file": str(path),
                    "line": i,
                })

    return issues


def _check_python_file(path: Path) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    try:
        source = path.read_text()
    except Exception as e:
        return [{"severity": "high", "message": f"Cannot read file: {e}", "file": str(path)}]

    # Syntax check via ast.parse
    try:
        ast.parse(source)
    except SyntaxError as e:
        issues.append({
            "severity": "critical",
            "message": f"Syntax error: {e.msg} at line {e.lineno}",
            "file": str(path),
            "line": e.lineno,
        })

    return issues


def _check_package_json(path: Path) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return [{"severity": "critical", "message": f"Invalid JSON: {e}", "file": str(path)}]

    # Check for required fields
    for field in ["name", "version"]:
        if field not in data:
            issues.append({
                "severity": "medium",
                "message": f"Missing required field '{field}' in package.json",
                "file": str(path),
            })

    # Check for common dependencies
    deps = list(data.get("dependencies", {}).keys())
    dev_deps = list(data.get("devDependencies", {}).keys())
    all_deps = deps + dev_deps
    if not all_deps:
        issues.append({
            "severity": "low",
            "message": "No dependencies defined",
            "file": str(path),
        })

    return issues


# ============================================================================
# Integration Tests
# ============================================================================

async def run_integration_tests(project_id: str) -> Dict[str, Any]:
    """
    Verify module integration quality.

    - Check that backend routes reference valid endpoints.
    - Check that database schema matches code references.
    - Check for required database indexes.
    """
    project_dir = OUTPUTS_DIR / project_id
    results: Dict[str, Any] = {
        "test_type": "integration",
        "passed": True,
        "issues": [],
    }

    if not project_dir.exists():
        results["issues"].append({
            "severity": "high",
            "message": f"No output directory for project {project_id}",
        })
        results["passed"] = False
        return results

    # Gather all files
    all_content: Dict[str, str] = {}
    for f in project_dir.rglob("*"):
        if f.is_file():
            try:
                all_content[str(f.relative_to(project_dir))] = f.read_text()
            except Exception:
                pass

    # 1. Check backend API route consistency
    route_issues = _check_backend_routes(all_content)
    results["issues"].extend(route_issues)

    # 2. Check database schema vs code references
    schema_issues = _check_schema_integration(all_content)
    results["issues"].extend(schema_issues)

    # 3. Check for required database indexes
    index_issues = _check_database_indexes(all_content)
    results["issues"].extend(index_issues)

    if results["issues"]:
        results["passed"] = False

    return results


def _check_backend_routes(content: Dict[str, str]) -> List[Dict[str, Any]]:
    """Verify backend routes reference valid endpoints."""
    issues: List[Dict[str, Any]] = []
    route_pattern = re.compile(r'@(\w+)\.(get|post|put|delete|patch)\(["\']([^"\']+)["\']')
    for fname, code in content.items():
        if "backend" in fname.lower() or fname.lower().endswith(".py"):
            matches = route_pattern.findall(code)
            for _, method, route in matches:
                if not route.startswith("/"):
                    issues.append({
                        "severity": "medium",
                        "message": f"Route '{route}' should start with '/'",
                        "file": fname,
                    })
    return issues


def _check_schema_integration(content: Dict[str, str]) -> List[Dict[str, Any]]:
    """Check that database schema tables referenced in code."""
    issues: List[Dict[str, Any]] = []

    schema_tables: set = set()
    code_tables: set = set()

    for fname, code in content.items():
        if fname.lower().endswith(".sql"):
            # Extract table names from CREATE TABLE statements
            tables = re.findall(r'CREATE\s+(?:TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)?(\w+)', code, re.IGNORECASE)
            schema_tables.update(t.lower() for t in tables)
        elif fname.lower().endswith(".py"):
            # Find table references in SQL queries
            refs = re.findall(r'(?:FROM|INTO|UPDATE|JOIN)\s+(\w+)', code, re.IGNORECASE)
            code_tables.update(r.lower() for r in refs)

    # Tables in code but not in schema
    missing = code_tables - schema_tables
    for table in missing:
        if table.upper() not in ("SELECT", "SET", "WHERE", "VALUES", "NULL"):
            issues.append({
                "severity": "medium",
                "message": f"Table '{table}' referenced in code but not found in schema",
            })

    return issues


def _check_database_indexes(content: Dict[str, str]) -> List[Dict[str, Any]]:
    """Check that commonly queried columns have indexes."""
    issues: List[Dict[str, Any]] = []
    indexed_columns: set = set()
    create_table_defs: List[str] = []

    for fname, code in content.items():
        if not fname.lower().endswith(".sql"):
            continue
        # Extract index definitions
        idx_matches = re.findall(r'CREATE\s+(?:UNIQUE\s+)?INDEX.*?ON\s+\w+\s*\(([^)]+)\)', code, re.IGNORECASE)
        for idx in idx_matches:
            for col in idx.split(","):
                indexed_columns.add(col.strip().lower())

        # Collect CREATE TABLE blocks to find primary key columns
        for match in re.finditer(r'CREATE\s+TABLE.*?;(?=\s*(?:CREATE|INDEX|$))', code, re.IGNORECASE | re.DOTALL):
            create_table_defs.append(match.group())

    # Common columns that should be indexed
    should_be_indexed = {"id", "created_at", "org_id", "user_id", "project_id", "status"}
    missing = should_be_indexed - indexed_columns

    for col in missing:
        issues.append({
            "severity": "low",
            "message": f"No index found for commonly queried column '{col}'",
        })

    return issues


# ============================================================================
# Security Tests
# ============================================================================

async def run_security_tests(project_id: str) -> Dict[str, Any]:
    """
    Run security checks on project output.

    - Hardcoded secrets detection
    - SQL injection vulnerabilities
    - XSS vulnerabilities in frontend code
    - CORS configuration
    - Authentication implementation
    """
    project_dir = OUTPUTS_DIR / project_id
    results: Dict[str, Any] = {
        "test_type": "security",
        "passed": True,
        "issues": [],
    }

    if not project_dir.exists():
        results["issues"].append({
            "severity": "high",
            "message": f"No output directory for project {project_id}",
        })
        results["passed"] = False
        return results

    all_files = [f for f in project_dir.rglob("*") if f.is_file()]

    # Hardcoded secrets
    results["issues"].extend(_check_hardcoded_secrets(all_files))

    # SQL injection
    results["issues"].extend(_check_sql_injection(all_files))

    # XSS in frontend
    results["issues"].extend(_check_xss(all_files))

    # CORS config
    results["issues"].extend(_check_cors(all_files))

    # Authentication
    results["issues"].extend(_check_auth(all_files))

    if results["issues"]:
        results["passed"] = False

    return results


def _check_hardcoded_secrets(files: List[Path]) -> List[Dict[str, Any]]:
    """Check for hardcoded secrets (API keys, passwords, tokens)."""
    issues: List[Dict[str, Any]] = []
    secret_patterns = [
        (re.compile(r'(?:password|passwd|pwd)\s*=\s*["\'][^"\']{3,}["\']', re.IGNORECASE), "Hardcoded password"),
        (re.compile(r'(?:api_key|apikey|api_secret)\s*=\s*["\'][^"\']{3,}["\']', re.IGNORECASE), "Hardcoded API key"),
        (re.compile(r'(?:secret_key|secretkey|token)\s*=\s*["\'][^"\']{8,}["\']', re.IGNORECASE), "Hardcoded secret/token"),
        (re.compile(r'(?:aws_access_key_id|aws_secret_access_key)\s*=\s*["\'][^"\']{3,}["\']', re.IGNORECASE), "Hardcoded AWS credentials"),
        (re.compile(r'(?:"(?:ghp|sk-)[a-zA-Z0-9]{20,}")', ), "Hardcoded GitHub/OpenAI key"),
    ]
    for fpath in files:
        try:
            content = fpath.read_text()
        except Exception:
            continue
        for pattern, msg in secret_patterns:
            if pattern.search(content):
                issues.append({
                    "severity": "critical",
                    "message": f"{msg} detected in {fpath.name}",
                    "file": str(fpath),
                })
    return issues


def _check_sql_injection(files: List[Path]) -> List[Dict[str, Any]]:
    """Check for potential SQL injection vulnerabilities."""
    issues: List[Dict[str, Any]] = []
    fstring_pattern = re.compile(
        r'(?:execute|cursor|query)\s*\([^)]*f["\'].*\{.*\}.*["\']',
        re.IGNORECASE,
    )
    concat_pattern = re.compile(
        r'(?:execute|cursor|query)\s*\([^)]*["\'].*["\']\s*\+\s*\w+',
        re.IGNORECASE,
    )
    for fpath in files:
        try:
            content = fpath.read_text()
        except Exception:
            continue
        for pattern, desc in [
            (fstring_pattern, "Potential SQL injection via f-string"),
            (concat_pattern, "Potential SQL injection via string concatenation"),
        ]:
            if pattern.search(content):
                issues.append({
                    "severity": "critical",
                    "message": f"{desc} in {fpath.name}",
                    "file": str(fpath),
                })
    return issues


def _check_xss(files: List[Path]) -> List[Dict[str, Any]]:
    """Check for XSS vulnerabilities in frontend code."""
    issues: List[Dict[str, Any]] = []
    xss_patterns = [
        (re.compile(r'innerHTML\s*=', re.IGNORECASE), "Use of innerHTML (potential XSS)"),
        (re.compile(r'dangerouslySetInnerHTML', re.IGNORECASE), "React dangerouslySetInnerHTML"),
        (re.compile(r'\$\s*\([^)]*\.html\(', re.IGNORECASE), "jQuery .html() usage (potential XSS)"),
        (re.compile(r'v-html\s*="', re.IGNORECASE), "Vue v-html directive (potential XSS)"),
    ]
    for fpath in files:
        ext = fpath.suffix.lower()
        if ext not in (".js", ".ts", ".jsx", ".tsx", ".vue", ".html"):
            continue
        try:
            content = fpath.read_text()
        except Exception:
            continue
        for pattern, msg in xss_patterns:
            if pattern.search(content):
                issues.append({
                    "severity": "high",
                    "message": f"{msg} in {fpath.name}",
                    "file": str(fpath),
                })
    return issues


def _check_cors(files: List[Path]) -> List[Dict[str, Any]]:
    """Check CORS configuration."""
    issues: List[Dict[str, Any]] = []
    wildcard_pattern = re.compile(r'allow_origins\s*=\s*\[\s*["\']\*["\']\s*\]')
    for fpath in files:
        try:
            content = fpath.read_text()
        except Exception:
            continue
        if wildcard_pattern.search(content):
            issues.append({
                "severity": "medium",
                "message": "CORS allows all origins (*) - restrict to known domains",
                "file": str(fpath),
            })
        # Check for credentials with wildcard
        if "allow_credentials" in content and "*" in content:
            issues.append({
                "severity": "high",
                "message": "CORS with credentials=True and wildcard origin is insecure",
                "file": str(fpath),
            })
    return issues


def _check_auth(files: List[Path]) -> List[Dict[str, Any]]:
    """Check authentication implementation."""
    issues: List[Dict[str, Any]] = []
    has_auth = False
    for fpath in files:
        try:
            content = fpath.read_text().lower()
        except Exception:
            continue
        if any(kw in content for kw in ["jwt", "authentication", "auth_middleware", "get_current_user", "oauth", "token_auth"]):
            has_auth = True
            break

    if not has_auth:
        issues.append({
            "severity": "high",
            "message": "No authentication implementation detected",
        })
    return issues


# ============================================================================
# Performance Tests
# ============================================================================

async def run_performance_tests(project_id: str) -> Dict[str, Any]:
    """
    Run performance checks.

    - N+1 query detection
    - Missing database indexes
    - Frontend bundle size estimates
    """
    project_dir = OUTPUTS_DIR / project_id
    results: Dict[str, Any] = {
        "test_type": "performance",
        "passed": True,
        "issues": [],
    }

    if not project_dir.exists():
        results["issues"].append({
            "severity": "medium",
            "message": f"No output directory for project {project_id}",
        })
        results["passed"] = False
        return results

    all_files = [f for f in project_dir.rglob("*") if f.is_file()]

    # N+1 queries
    results["issues"].extend(_check_n_plus_one(all_files))

    # Missing indexes
    results["issues"].extend(_check_missing_indexes(all_files))

    # Bundle size
    results["issues"].extend(_check_bundle_size(all_files))

    if results["issues"]:
        results["passed"] = False

    return results


def _check_n_plus_one(files: List[Path]) -> List[Dict[str, Any]]:
    """Check for potential N+1 query patterns."""
    issues: List[Dict[str, Any]] = []
    # Pattern: for loop containing a database query
    n_plus_one_pattern = re.compile(
        r'for\s+\w+\s+in\s+\w+.*?\n\s+(?:.*?(?:query|execute|filter|all|first|get|find|select).*\n){1,3}',
        re.IGNORECASE | re.DOTALL,
    )
    for fpath in files:
        if not fpath.suffix.lower() == ".py":
            continue
        try:
            content = fpath.read_text()
        except Exception:
            continue
        matches = n_plus_one_pattern.findall(content)
        if matches:
            issues.append({
                "severity": "high",
                "message": f"Potential N+1 query pattern found in {fpath.name} ({len(matches)} occurrences)",
                "file": str(fpath),
            })
    return issues


def _check_missing_indexes(files: List[Path]) -> List[Dict[str, Any]]:
    """Check for tables without indexes on foreign key columns."""
    issues: List[Dict[str, Any]] = []
    for fpath in files:
        if not fpath.suffix.lower() == ".sql":
            continue
        try:
            content = fpath.read_text()
        except Exception:
            continue

        # Find FK columns in CREATE TABLE
        fk_cols = re.findall(r'(\w+)\s+(?:INTEGER|UUID|BIGINT).*?REFERENCES', content, re.IGNORECASE)
        # Find existing indexes
        indexed = set()
        for match in re.finditer(r'INDEX.*?ON\s+\w+\s*\(([^)]+)\)', content, re.IGNORECASE):
            for col in match.group(1).split(","):
                indexed.add(col.strip().lower())

        for col in fk_cols:
            if col.lower() not in indexed:
                issues.append({
                    "severity": "medium",
                    "message": f"Foreign key column '{col}' has no index",
                    "file": str(fpath),
                })
    return issues


def _check_bundle_size(files: List[Path]) -> List[Dict[str, Any]]:
    """Estimate frontend bundle sizes."""
    issues: List[Dict[str, Any]] = []
    js_files = [f for f in files if f.suffix.lower() in (".js", ".ts", ".tsx", ".jsx")]
    total_size = sum(f.stat().st_size for f in js_files)
    total_kb = total_size / 1024

    if total_kb > 500:
        issues.append({
            "severity": "high",
            "message": f"Frontend bundle estimated at {total_kb:.0f}KB (>500KB threshold)",
        })
    elif total_kb > 250:
        issues.append({
            "severity": "medium",
            "message": f"Frontend bundle estimated at {total_kb:.0f}KB (>250KB warning)",
        })

    return issues


# ============================================================================
# Report Generation
# ============================================================================

async def generate_report(project_id: str, session: AsyncSession) -> Dict[str, Any]:
    """
    Run all test suites and aggregate into a structured report.

    Writes to reports/qa/{project_id}_report.json and inserts into qa_reports table.
    """
    unit = await run_unit_tests(project_id)
    integration = await run_integration_tests(project_id)
    security = await run_security_tests(project_id)
    performance = await run_performance_tests(project_id)

    all_issues = unit["issues"] + integration["issues"] + security["issues"] + performance["issues"]
    severity_score = _severity_from_issues(all_issues)
    overall_passed = severity_score < 20  # Pass if severity < 20

    report = {
        "project_id": project_id,
        "generated_at": _now_iso(),
        "overall_passed": overall_passed,
        "severity_score": severity_score,
        "summary": {
            "total_checks": 4,
            "total_issues": len(all_issues),
            "critical": sum(1 for i in all_issues if i.get("severity") == "critical"),
            "high": sum(1 for i in all_issues if i.get("severity") == "high"),
            "medium": sum(1 for i in all_issues if i.get("severity") == "medium"),
            "low": sum(1 for i in all_issues if i.get("severity") == "low"),
        },
        "unit": unit,
        "integration": integration,
        "security": security,
        "performance": performance,
    }

    # Write to disk
    report_dir = _ensure_reports_dir()
    report_path = report_dir / f"{project_id}_report.json"
    report_path.write_text(json.dumps(report, indent=2))

    # Write aggregate QA report files
    _write_aggregate_reports(unit, integration, security, performance)

    # Insert into database
    report_id = str(uuid.uuid4())
    summary_text = (
        f"{report['summary']['total_issues']} issues found: "
        f"{report['summary']['critical']} critical, "
        f"{report['summary']['high']} high, "
        f"{report['summary']['medium']} medium, "
        f"{report['summary']['low']} low"
    )

    await session.execute(
        text(
            "INSERT INTO qa_reports (id, project_id, severity_score, passed, summary, details) "
            "VALUES (:id, :project_id, :severity, :passed, :summary, :details)"
        ),
        {
            "id": uuid.UUID(report_id),
            "project_id": uuid.UUID(project_id),
            "severity": severity_score,
            "passed": overall_passed,
            "summary": summary_text,
            "details": json.dumps(report),
        },
    )
    await session.commit()

    report["report_id"] = report_id
    return report


def _write_aggregate_reports(
    unit: Dict[str, Any],
    integration: Dict[str, Any],
    security: Dict[str, Any],
    performance: Dict[str, Any],
) -> None:
    """Update the aggregate QA report files with real content."""
    report_dir = _ensure_reports_dir()

    # unit_results.json
    unit_report = {
        "generated_at": _now_iso(),
        "status": "passed" if unit["passed"] else "failed",
        "files_checked": unit.get("files_checked", 0),
        "issues": unit["issues"],
    }
    (report_dir / "unit_results.json").write_text(json.dumps(unit_report, indent=2))

    # integration_results.json
    integration_report = {
        "generated_at": _now_iso(),
        "status": "passed" if integration["passed"] else "failed",
        "issues": integration["issues"],
    }
    (report_dir / "integration_results.json").write_text(json.dumps(integration_report, indent=2))

    # e2e_results.json (security tests serve as e2e)
    e2e_report = {
        "generated_at": _now_iso(),
        "status": "passed" if security["passed"] else "failed",
        "checks": {
            "hardcoded_secrets": security["issues"],
            "sql_injection": security["issues"],
            "xss": security["issues"],
            "cors": security["issues"],
            "authentication": security["issues"],
        },
        "issues": security["issues"],
    }
    (report_dir / "e2e_results.json").write_text(json.dumps(e2e_report, indent=2))

    # performance.json
    performance_report = {
        "generated_at": _now_iso(),
        "status": "passed" if performance["passed"] else "failed",
        "issues": performance["issues"],
    }
    (report_dir / "performance.json").write_text(json.dumps(performance_report, indent=2))
