# ADR-006: Docker Compose First, Kubernetes for Production Scale

**Date:** 2026-04-28
**Status:** Accepted
**Context:** Container orchestration strategy for development and production

## Context

The Software Factory V1 system consists of multiple services that must run together:

| Service | Image | Resource Limit |
|---------|-------|---------------|
| PostgreSQL | postgres:16 | 512M, 1 CPU |
| Redis | redis:7-alpine | 256M, 0.5 CPU |
| API | python:3.11-slim (FastAPI) | 512M, 1 CPU |
| Frontend | node:20 (Next.js) | 256M, 0.5 CPU |
| Worker | python:3.11-slim | 512M, 1 CPU, 3 replicas |
| Prometheus | prom/prometheus | 512M, 1 CPU |
| Grafana | grafana/grafana | 256M, 0.5 CPU |

The orchestration layer must support local development, staging, and production environments.

## Decision

We chose a **two-tier orchestration strategy**:

1. **Docker Compose** for development and staging (current): Defined in `docker-compose.yml` (production) and `docker-compose.override.yml` (development overrides).
2. **Kubernetes** for production scale (future): Planned migration when multi-node deployment, auto-scaling, or advanced traffic management is required.

## Consequences

### Positive (Docker Compose -- Current)

- **Single-file configuration**: All service definitions, resource limits, health checks, volume mounts, and network topology are in one file (`docker-compose.yml`). This makes the system easy to understand and modify.
- **Development overrides**: `docker-compose.override.yml` adds pgAdmin, enables debug mode, mounts source volumes for hot-reloading, and exposes additional ports without modifying the production configuration.
- **Health checks**: Each service has a health check defined (`pg_isready`, `redis-cli ping`, HTTP health endpoints). Compose uses these for dependency ordering (`condition: service_healthy`).
- **Resource limits**: CPU and memory limits are enforced at the container level, preventing any single service from consuming all host resources.
- **Network isolation**: The `internal` network (defined with `internal: true`) isolates PostgreSQL and Redis from external access. Only the API, frontend, and worker connect to both networks.
- **Security hardening**: All containers use `read_only: true` and `no-new-privileges:true` security options, reducing the attack surface.
- **Zero orchestration overhead**: No control plane, no etcd cluster, no kubelet configuration. The developer runs `docker compose up -d` and the full stack starts.

### Positive (Why Kubernetes is Deferred)

- **Current scale**: 7 services with 3 worker replicas = 9 containers. Docker Compose handles this trivially. Kubernetes adds complexity that is not justified at this scale.
- **Operational burden**: Kubernetes requires dedicated expertise to operate (cluster management, RBAC, network policies, ingress controllers, persistent volume claims).
- **Local development**: Docker Compose runs on a laptop. Kubernetes requires Minikube, Kind, or a cloud cluster for local testing.
- **Time-to-value**: The team can ship features faster with Compose. Kubernetes migration can happen when the business case is clear.

### Negative (Docker Compose Limitations)

- **No auto-scaling**: Worker count is fixed at 3 (`deploy.replicas: 3` in compose, but this is only a Docker Swarm directive). Kubernetes HPA would scale workers based on queue depth.
- **No rolling updates**: Updating a service requires `docker compose down && docker compose up`, causing downtime. Kubernetes supports rolling updates with zero downtime.
- **No self-healing**: If a node fails, containers are not automatically rescheduled. Kubernetes handles this automatically.
- **No advanced networking**: Ingress controllers, TLS termination, and rate limiting must be handled by a reverse proxy (nginx/traefik) rather than native K8s ingress.
- **Volume management**: Docker Compose uses named volumes managed by Docker. Kubernetes persistent volumes provide more flexibility (dynamic provisioning, reclaim policies).

### Migration Path (Future)

When migrating to Kubernetes:

1. Convert `docker-compose.yml` to K8s manifests using Kompose or manual conversion.
2. Define Deployments, Services, ConfigMaps, Secrets, and Ingress resources.
3. Configure liveness and readiness probes (mapping from Compose health checks).
4. Set up a PersistentVolumeClaim for PostgreSQL data.
5. Deploy an ingress controller (nginx or traefik) for TLS termination.
6. Configure Horizontal Pod Autoscaler for worker Deployment based on Redis queue depth.
7. Implement network policies for the `internal` network equivalent.

## References

- Production compose: `ai-production-os/docker-compose.yml`
- Dev overrides: `ai-production-os/docker-compose.override.yml`
- CI validation: `.github/workflows/ci.yml` (validates both compose files)
- Worker scaling: `WORKER_COUNT` environment variable
