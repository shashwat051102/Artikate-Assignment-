# Section 2 - Rate-Limited Async Email Queue

## Requirements and decision

The platform can receive 2,000 transactional-email requests in ten seconds, while the provider permits only 200 emails per minute. The system must preserve work during bursts, retry transient failures, and recover a task when a worker disappears mid-execution.

I selected **Celery with Redis** for the broker and result backend.

| Option | Advantages | Costs and reason not selected/selected |
| --- | --- | --- |
| Celery + Redis (selected) | Mature task acknowledgement, retry, routing, observability, and a small local Docker footprint. | At-least-once delivery means the provider integration needs an idempotency key. This is an acceptable and explicit reliability trade-off. |
| Django Q | Lower conceptual overhead for a small Django-only deployment. | It does not add enough value over Celery for this task and makes the requested Celery acknowledgement discussion artificial. |
| Custom Redis queue | Full control of payload format and scheduling. | It would require reimplementing visibility timeouts, recovery, retry scheduling, and operational tooling. That adds risk without improving this assessment solution. |

## Data flow

```text
application request
  -> Celery task published to Redis broker
  -> Celery worker reserves rate capacity through Redis Lua
  -> email-provider adapter
       -> success: task acknowledges
       -> transient failure: Celery retry with exponential backoff
       -> permanent/exhausted failure: Redis Stream dead-letter message
```

Each payload contains a task/job ID and a provider-facing idempotency key. The latter makes a redelivery after a worker crash safe at the provider boundary.

## Rate-limiter choice

I chose a **sliding window** implemented as a Redis sorted set. The Lua script in `apps/notifications/limiter.py` executes these commands atomically:

1. `ZREMRANGEBYSCORE` removes members older than the rolling 60-second boundary.
2. `ZCARD` counts the remaining provider-send reservations.
3. When count is below 200, `ZADD` inserts the unique job/attempt member with the current timestamp.
4. `PEXPIRE` bounds Redis memory use.

The script returns either permission or the exact time until the earliest reservation expires. All concurrent workers execute the script serially in Redis, so a check cannot race a separate increment. A fixed window would be simpler (`INCR` plus `EXPIRE`) but permits up to 400 closely spaced sends at a minute boundary. A token bucket permits controlled bursts; the provider's stated limit is better represented by a strict rolling window.

On a Redis error, the task **fails closed**: it retries instead of calling the provider without a recorded reservation. This protects the provider limit and preserves the task in Celery, at the cost of delayed delivery during a Redis outage.

## Retries, dead letters, and worker loss

Transient provider failures use `Task.retry()` with exponential backoff (`2 ** retries`, capped at 300 seconds). Rate-limit rejection also calls `Task.retry(countdown=retry_after)`; there is no `time.sleep()`, so a worker slot is never held idle. Permanent errors, or a transient failure after the maximum retry count, are appended with `XADD` to the `email-dead-letter` Redis Stream. The message includes task ID, recipient, exception, retry count, and failure timestamp for inspection or replay.

The relevant Celery settings are:

```python
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_TASK_ACKS_ON_FAILURE_OR_TIMEOUT = False
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 3600}
```

If a worker is `SIGKILL`ed after receiving a task but before acknowledging it, Redis does not have an acknowledgement. Once its visibility timeout expires, Celery makes the task available again. This is at-least-once processing, not exactly-once processing; the idempotency key is the deliberate duplicate-delivery defence.

## Test strategy

`tests/test_notifications.py` submits 500 distinct jobs to the queue simulation driven by the same `SlidingWindowRateLimiter` used by the Celery task. It verifies that all jobs reach a terminal sent outcome, no 60-second window contains more than 200 attempts, and an intentionally transient provider failure is retried. A separate test verifies the Redis Stream dead-letter envelope. The fake Redis client is a deterministic contract double for CI; production code invokes Redis `EVAL` and `XADD` directly.
