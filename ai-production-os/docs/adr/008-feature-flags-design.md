# ADR-008: Feature Flags Architecture

**Date:** 2026-04-28
**Status:** Proposed
**Context:** Controlled rollout of new features and experimental capabilities

## Context

The Software Factory V1 system serves multiple customer tiers (Starter, Growth, Pro, Enterprise) with different feature sets. As the platform evolves, we need a mechanism to:

- Enable/disable features per organization or user
- Roll out features gradually (canary deployments)
- A/B test new model routing strategies
- Disable problematic features without redeploying
- Support enterprise-only features (SSO, on-prem, custom agents)

The enterprise feature list is defined in `ai-production-os/enterprise/features.md` and includes SSO/SAML, RBAC, audit trails, private model clusters, on-prem deployment, SLA support, custom agents, dedicated success manager, and security review packs.

## Decision

We propose a **database-backed feature flag system** using a `feature_flags` table in PostgreSQL, with in-memory caching in the application layer for performance.

### Proposed Schema

```sql
CREATE TABLE feature_flags (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    flag_key TEXT NOT NULL UNIQUE,
    description TEXT,
    enabled BOOLEAN DEFAULT FALSE,
    rollout_pct INTEGER DEFAULT 0,  -- 0-100 percentage of users
    org_whitelist UUID[] DEFAULT '{}',  -- specific orgs that always get the flag
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_feature_flags_key ON feature_flags(flag_key);
```

### Proposed API

```python
# In core/feature_flags.py
from functools import lru_cache
import time

@lru_cache(maxsize=1024)
def is_flag_enabled(flag_key: str, org_id: str = None, user_id: str = None) -> bool:
    """Check if a feature flag is enabled for the given org/user."""
    # 1. Check org whitelist
    # 2. Check rollout percentage (deterministic hash of user_id)
    # 3. Return enabled status
```

## Consequences

### Positive

- **Gradual rollout**: The `rollout_pct` column enables percentage-based rollout. Users are assigned to a cohort based on a deterministic hash of their user_id, ensuring consistent flag evaluation.
- **Targeted enablement**: The `org_whitelist` column allows enabling flags for specific organizations (useful for beta testers and enterprise customers).
- **No redeploy required**: Flag changes take effect immediately (with cache invalidation), enabling operators to enable/disable features without a deployment.
- **Audit trail**: Flag changes can be logged to an `audit_log` table for compliance.
- **Plan-based gating**: Feature flags integrate with the billing tiers (`billing/pricing.json`). Starter tier users might not see enterprise features, while Enterprise users get all flags enabled.

### Negative

- **Cache invalidation**: Flag state is cached in-memory. Changes to the database require cache invalidation across all API instances. Redis pub/sub or periodic polling can solve this.
- **Flag debt**: Over time, unused flags accumulate. A cleanup process is needed to remove deprecated flags.
- **Testing complexity**: Feature flags multiply the number of code paths to test. Each flag doubles the test matrix.
- **Consistency**: In a multi-instance deployment, in-memory cache means different API instances may evaluate flags differently until the cache expires or is invalidated.

### Trade-offs Considered

| Alternative | Rejected Because |
|-------------|-----------------|
| Environment variables | Requires redeploy to change, no per-user/org granularity |
| Config files | Same as env vars, plus file distribution complexity |
| Third-party (LaunchDarkly) | Adds cost and external dependency; overkill for current scale |
| Redis-backed flags | Adds dependency; database is sufficient for current scale |
| Code-based (if/else) | Requires redeploy, no gradual rollout |

### Flag Categories

| Category | Examples |
|----------|----------|
| **Feature rollout** | `new_dashboard`, `bulk_import`, `webhook_v2` |
| **Model routing** | `use_codestral_for_backend`, `enable_deepseek_for_db` |
| **Enterprise** | `sso_enabled`, `audit_trail`, `private_model_cluster` |
| **Experimental** | `dag_optimization`, `cost_estimator_v2`, `parallel_qa` |
| **Kill switches** | `billing_enabled`, `cache_enabled`, `dlq_alerts` |

## References

- Enterprise features: `ai-production-os/enterprise/features.md`
- Billing tiers: `ai-production-os/billing/pricing.json`
- Organization model: `ai-production-os/database/schema.sql` (`organizations` table)
