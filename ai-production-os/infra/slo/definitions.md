# SLO Definitions

## Overview

Service Level Objectives (SLOs) define the reliability targets for each system component.
Error budgets define how much unreliability is acceptable. When error budgets are exhausted,
feature releases are frozen until reliability is restored.

---

## Availability

### API Availability
- **Target:** 99.9% uptime
- **Measurement:** `up` metric from Prometheus, checked every 10 seconds
- **Allowable downtime:** ~43 minutes per month
- **SLI:** `(1 - rate(ai_os_http_requests_total{status_code=~"5.."}[30d]) / rate(ai_os_http_requests_total[30d])) * 100`
- **Alerting:** Triggers Critical alert ServiceDown at 1 minute of detected downtime

### Build Pipeline Success Rate
- **Target:** 99% success rate (weekly rolling window)
- **Measurement:** `ai_os_build_jobs_total` with status labels
- **SLI:** `(rate(ai_os_build_jobs_total{status="success"}[7d]) / rate(ai_os_build_jobs_total[7d])) * 100`
- **Alerting:** Triggers Critical alert BuildFailureRateHigh when failure rate exceeds 20%

### Health Check Endpoint
- **Target:** 100% availability (zero downtime for /health and /metrics)
- **Measurement:** Prometheus `up` metric
- **SLI:** `avg(up{job=~".*(api|worker).*"}[30d]) * 100`
- **Alerting:** Immediate page on any health check failure

### Queue Processing Availability
- **Target:** 99.5% of jobs processed within SLO time
- **Measurement:** Time from job enqueue to job start
- **SLI:** `histogram_quantile(0.99, rate(ai_os_build_jobs_queue_time_seconds_bucket[30d]))`

---

## Latency

### API Response Time
| Percentile | Target | Measurement |
|------------|--------|-------------|
| p50        | < 100ms | `rate(ai_os_http_request_duration_seconds_bucket[5m])` |
| p95        | < 500ms | `histogram_quantile(0.95, rate(ai_os_http_request_duration_seconds_bucket[5m]))` |
| p99        | < 2000ms | `histogram_quantile(0.99, rate(ai_os_http_request_duration_seconds_bucket[5m]))` |

### Build Pipeline Latency
| Phase | Target | Measurement |
|-------|--------|-------------|
| Queue to start | < 30s | `ai_os_build_jobs_queue_time_seconds_bucket` |
| Average build time | < 120s | `rate(ai_os_build_jobs_duration_seconds_sum[5m]) / rate(ai_os_build_jobs_duration_seconds_count[5m])` |
| Build p95 | < 300s | `histogram_quantile(0.95, rate(ai_os_build_jobs_duration_seconds_bucket[5m]))` |

### Model Inference Latency
| Percentile | Target | Measurement |
|------------|--------|-------------|
| p50        | < 30s | `rate(ai_os_model_inference_duration_seconds_sum[5m]) / rate(ai_os_model_inference_duration_seconds_count[5m])` |
| p95        | < 120s | `histogram_quantile(0.95, rate(ai_os_model_inference_duration_seconds_bucket[5m]))` |

### Cache Hit Latency
| Metric | Target |
|--------|--------|
| Redis cache hit p50 | < 5ms |
| Redis cache miss p95 | < 50ms |

---

## Error Budget

### Monthly Error Budget (99.9% Availability SLO)
- **Monthly budget:** 0.1% = ~43 minutes of downtime or equivalent error rate
- **Weekly budget:** 0.1% / 4.33 = ~10 minutes
- **Daily budget:** 0.1% / 30 = ~1.44 minutes

### Burn Rate Alerting

| Burn Rate | Budget Exhaustion | Action | Alert |
|-----------|-------------------|--------|-------|
| 14.4x (fast) | 1 day | **Page on-call immediately** | `ErrorBudgetFastBurn` |
| 6x (medium) | 1 week | Page within 1 hour | `ErrorBudgetMediumBurn` |
| 1x (slow) | 1 month | Create ticket for next sprint | `ErrorBudgetSlowBurn` |
| 0.1x (info) | 10 months | Dashboard notification only | `ErrorBudgetInfo` |

### Burn Rate Queries

```promql
# Fast burn (14.4x) - 1-day budget exhaustion
rate(ai_os_http_requests_total{status_code=~"5.."}[5m])
/
rate(ai_os_http_requests_total[5m])
>
(0.001 / (3600 * 24)) * 14.4

# Slow burn (1x) - 30-day budget exhaustion
rate(ai_os_http_requests_total{status_code=~"5.."}[1h])
/
rate(ai_os_http_requests_total[1h])
>
(0.001 / (3600 * 24 * 30)) * 1
```

### Error Budget Policy

1. **Budget > 50% remaining:** Normal release cadence. All features allowed.
2. **Budget 20-50% remaining:** Increased testing requirements. No experimental features.
3. **Budget < 20% remaining:** Feature freeze. Only reliability and security fixes.
4. **Budget exhausted:** Complete feature freeze. War room if critical burn rate.
5. **Post-incident:** Blameless post-mortem within 48 hours. Update SLOs if needed.

---

## Capacity

| Resource | Target | Alert Threshold |
|----------|--------|-----------------|
| CPU utilization | < 70% avg, < 90% peak | 80% sustained |
| Memory utilization | < 75% avg, < 90% peak | 85% sustained |
| Disk utilization | < 70% used | 90% used |
| DB connections | < 70% of max_connections | 90% of max_connections |
| Queue depth | < 50 pending jobs | 100 pending jobs |

---

## Review Cycle

SLOs are reviewed quarterly. Adjustments are made based on:
- Observed error budget consumption
- Business priority changes
- Infrastructure improvements
- Customer feedback on reliability

Current review date: 2026-04-28
Next review date: 2026-07-28
