# ADR-003: Redis Queue (Current) Over RabbitMQ (Future)

**Date:** 2026-04-28
**Status:** Accepted -- provisional (RabbitMQ planned for scale phase)
**Context:** Job queue technology for worker task distribution

## Context

The Software Factory V1 worker system processes jobs from a queue. Each job contains multiple modules (planning, database, backend, frontend, QA, etc.) that are executed sequentially by worker processes. The queue must support:

- Atomic enqueue/dequeue operations
- Job status tracking (queued, running, done, failed)
- Dead-letter queue for exhausted retries
- Queue depth monitoring for scaling decisions
- Fallback behavior when the queue is unavailable

The current implementation uses Redis lists (`workers/distributed_queue.py`) with an in-memory fallback. This ADR documents why Redis was chosen for the current stage and why RabbitMQ is planned for a future scaling phase.

## Decision

We chose **Redis lists** (`LPUSH`/`BRPOP`) as the queue backend for the current development stage, with **RabbitMQ** planned as a future migration when the system scales beyond single-node deployment.

Redis is specified in `docker-compose.yml` as `image: redis:7-alpine` with the queue implementation in `workers/distributed_queue.py`.

## Consequences

### Positive (Redis -- Current Stage)

- **Operational simplicity**: Redis is already running in the stack for caching and session storage. Adding it as a queue backend requires no additional service.
- **Low latency**: Redis in-memory operations (sub-millisecond) are faster than RabbitMQ's disk-backed persistence for short-lived jobs.
- **Simple API**: `LPUSH`, `BRPOP`, `LLEN`, `HSET` map directly to enqueue, dequeue, queue depth, and status tracking with minimal code.
- **Built-in fallback**: The queue implementation (`distributed_queue.py`) degrades gracefully to an in-memory Python list when Redis is unavailable, providing resilience during startup or network partitions.
- **Connection pooling**: `redis.ConnectionPool` with `max_connections=20` is configured and reused across worker threads.

### Positive (Why RabbitMQ is Deferred)

- **No dead-weight features**: RabbitMQ provides exchanges, routing keys, message acknowledgment, and persistence -- features not needed until multi-tenant, multi-workload scenarios.
- **Lower resource cost**: Redis at 256M memory is cheaper than RabbitMQ at 512M+ memory for current load profiles.
- **Fewer moving parts**: One fewer service to monitor, backup, and secure.

### Negative (Redis Limitations)

- **No message durability guarantees**: Redis persistence (AOF/RDB) is best-effort. If the container crashes before AOF sync, queued jobs are lost. RabbitMQ provides mirrored queues and publisher confirms.
- **No native acknowledgment**: Redis `BRPOP` removes the message from the list immediately. If a worker crashes mid-processing, the job is lost unless the application re-enqueues it. RabbitMQ's `basic.ack` model guarantees at-least-once delivery.
- **No complex routing**: All workers pull from the same queue. RabbitMQ could route high-priority jobs to dedicated workers and long-running jobs to separate queues.
- **No built-in DLQ**: The dead-letter queue is implemented as a separate Redis list (`worker:dlq`) managed by application code. RabbitMQ has native dead-letter exchange support.
- **Scaling ceiling**: Redis single-node is limited to ~100K operations/second. Beyond that, Redis Cluster adds operational complexity. RabbitMQ scales horizontally with federation/shovels.

### Trade-offs Considered

| Alternative | Rejected For Current Stage | Accepted For Future |
|-------------|---------------------------|---------------------|
| Redis lists | Limited durability, no ack model | -- |
| RabbitMQ | Overkill for current load | Planned for multi-tenant scaling |
| AWS SQS | Cloud lock-in, latency overhead | Possible for cloud-native deployment |
| Celery | Task framework lock-in, adds complexity | Could be layered on top of RabbitMQ |
| Apache Kafka | Massive overkill for current throughput | Future for event sourcing |

### Migration Path (Future)

When migrating to RabbitMQ:

1. Replace `workers/distributed_queue.py` with an AMQP client (e.g., `aio-pika` or `pika`).
2. Define exchanges and queues per module type.
3. Implement `basic.ack` in `WorkerThread.run()` for at-least-once delivery.
4. Configure a dead-letter exchange for the DLQ.
5. Maintain the in-memory fallback for development environments.

## References

- Queue implementation: `workers/distributed_queue.py`
- Worker pool: `workers/worker_pool.py`
- DLQ implementation: `workers/dead_letter.py`
- Docker Compose: `ai-production-os/docker-compose.yml` (redis service, line 33)
- Worker config: `WORKER_COUNT`, `REDIS_URL`, `REDIS_DLQ_KEY` environment variables
