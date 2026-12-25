"""AI Production OS core package."""

from .database import (
    DATABASE_URL,
    close_engine,
    get_db_session,
    get_engine,
    get_session_context,
    get_session_factory,
    health_check,
    set_org_context,
)
from .models import Base

# Observability exports
from .logging_config import get_logger, LoggingMiddleware
from .metrics import PrometheusMiddleware
from .trace import TraceMiddleware
from .error_handler import setup_error_handling
from .health import get_health_response

# Cache exports
from .cache import (
    CACHE_TTL_DEFAULT,
    CACHE_TTL_DASHBOARD,
    CACHE_TTL_PROJECT_LIST,
    CACHE_TTL_METRICS,
    cache_key,
    cache_key_raw,
    get,
    set as cache_set,
    delete as cache_delete,
    invalidate_pattern,
    get_or_set,
    get_or_set_async,
    multi_get,
    multi_set,
    stats as cache_stats,
    health_check as cache_health_check,
    clear_all as cache_clear_all,
    list_keys as cache_list_keys,
)
from .query_cache import (
    invalidate_project_cache,
    invalidate_all_project_caches,
    invalidate_dashboard_caches,
    invalidate_project_detail,
)
from .cache_warmer import warm_on_startup, start_background_warming

__all__ = [
    "DATABASE_URL",
    "Base",
    "close_engine",
    "get_db_session",
    "get_engine",
    "get_session_context",
    "get_session_factory",
    "health_check",
    "set_org_context",
    # Observability
    "get_logger",
    "LoggingMiddleware",
    "PrometheusMiddleware",
    "TraceMiddleware",
    "setup_error_handling",
    "get_health_response",
    # Cache
    "CACHE_TTL_DEFAULT",
    "CACHE_TTL_DASHBOARD",
    "CACHE_TTL_PROJECT_LIST",
    "CACHE_TTL_METRICS",
    "cache_key",
    "cache_key_raw",
    "cache_set",
    "cache_delete",
    "invalidate_pattern",
    "get_or_set",
    "get_or_set_async",
    "multi_get",
    "multi_set",
    "cache_stats",
    "cache_health_check",
    "cache_clear_all",
    "cache_list_keys",
    # Query cache
    "invalidate_project_cache",
    "invalidate_all_project_caches",
    "invalidate_dashboard_caches",
    "invalidate_project_detail",
    # Cache warming
    "warm_on_startup",
    "start_background_warming",
]
