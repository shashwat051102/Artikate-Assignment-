# Artikate Backend Assessment - Project Plan

## Objective

Deliver a focused Django project that satisfies all four required assessment sections, runs locally from a clean environment in under five minutes, and documents the technical reasoning behind every significant choice.

## Architecture at a Glance

```text
HTTP request
    |
    +--> Tenant middleware --> ContextVar tenant context --> Scoped Django ORM
    |
    +--> Order summary API --> PostgreSQL
    |
    +--> Email request --> Celery/Redis broker --> rate-limited email task
                                                   |
                                                   +--> Email provider
                                                   +--> Redis Stream dead-letter queue
```

| Concern | Chosen approach | Rationale |
| --- | --- | --- |
| Web/API | Django and Django ORM | Keeps the assessment centred on Django mechanisms and readable code. |
| Relational data | PostgreSQL | Supports realistic joins, indexes, query plans, and production-like ORM behaviour. |
| Background work | Celery with Redis | Provides mature task routing, retry, acknowledgement, and worker-recovery behaviour. |
| Rate limiting | Redis sliding window implemented in Lua | Gives an atomic, exact rolling limit of 200 emails per 60 seconds. |
| Tenant isolation | `contextvars.ContextVar`, middleware, and a scoped manager/queryset | Provides async-safe request context and fails closed when tenant context is absent. |
| Observability | django-silk plus structured application logs | Produces the profiler evidence required for query optimisation and makes failures traceable. |
| Local environment | Docker Compose | Starts PostgreSQL and Redis predictably and supports a clean, quick setup. |

## Repository Layout

```text
.
├── config/                 # Django settings, URLs, ASGI/WSGI, Celery app
├── apps/
│   ├── orders/             # Models and order-summary performance scenario
│   ├── notifications/      # Email task, rate limiter, retries, DLQ
│   └── tenants/            # Tenant context, middleware, scoped ORM tools
├── tests/                  # Unit and integration tests
├── docker-compose.yml      # PostgreSQL and Redis services
├── README.md               # Setup and execution instructions
├── DESIGN.md               # Section 2 trade-offs and system design
├── ANSWERS.md              # Written responses for all sections
├── PLAN.md                 # This implementation plan
└── .env.example            # Non-secret environment variable template
```

## Work Plan

### Phase 1 — Foundation

1. Create the Django project and the `orders`, `notifications`, and `tenants` apps.
2. Add Docker Compose services for PostgreSQL and Redis.
3. Configure environment-driven settings and provide `.env.example`; do not commit secrets.
4. Configure pytest/Django test settings and a single command that runs the full suite.
5. Write the README setup path and verify a clean setup completes within five minutes.

**Exit criteria:** the application, test suite, PostgreSQL, and Redis start successfully from a clean checkout.

### Phase 2 — Section 1: Diagnose a Broken System

Model an `Order` with a single-valued `Customer` relationship and a collection of `OrderItem` records. Create an intentionally inefficient order-summary endpoint that dereferences related objects while serialising each order.

1. Write an incident investigation log in `ANSWERS.md`:
   - reproduce the slow response with an account containing more than 200 orders;
   - confirm whether the regression correlates with data size, deployment configuration, database health, or external dependencies;
   - capture django-silk request and SQL evidence;
   - inspect the generated SQL and query count before selecting a root cause.
2. Identify N+1 querying as the root-cause category.
3. Implement the failing queryset/view and record its query count. It should exhibit one base query plus per-order related-object queries.
4. Fix the endpoint with `select_related("customer")` for the foreign key, `prefetch_related("items")` for the collection, and `annotate()` for aggregates that belong in SQL.
5. Capture django-silk evidence before and after the fix.

**Explanation to include:** `select_related()` uses SQL joins and hydrates single-valued related objects from the joined result; `prefetch_related()` uses bounded additional queries and joins the data in Python. This replaces query growth proportional to the order count with a constant number of queries.

**Exit criteria:** profiler evidence shows a constant query count relative to the number of orders and the regression is explained at ORM and database levels.

### Phase 3 — Section 2: Rate-Limited Async Job Queue

#### Decision

Use Celery with Redis as broker and result backend.

| Option | Trade-off |
| --- | --- |
| Celery + Redis (selected) | Reliable task lifecycle controls, established retry semantics, and straightforward local operation. It adds configuration and at-least-once delivery semantics. |
| Django Q | A smaller abstraction, but a less broadly operated queue ecosystem and less useful experience for the required Celery crash-handling discussion. |
| Custom queue | Maximum control, but recreates delivery and recovery mechanisms that Celery already provides; unnecessary risk for this time-boxed task. |

#### Processing Flow

1. A request submits an email task to the Redis-backed Celery broker.
2. The worker invokes an in-house Redis rate limiter before calling the provider.
3. If the rolling window has capacity, the task sends the email with an idempotency key.
4. If capacity is unavailable, the task uses `self.retry(countdown=...)` to reschedule itself; it never calls `time.sleep()`.
5. Transient provider errors retry with exponential backoff and jitter.
6. A task exceeding its retry policy writes a failure envelope to a Redis Stream dead-letter queue, including task ID, payload reference, error, timestamp, and attempt count.

#### Rate Limiter

Use a Redis sorted-set sliding window and execute all state changes in a Lua script:

1. `ZREMRANGEBYSCORE` removes timestamps older than 60 seconds.
2. `ZCARD` reads the current in-window send count.
3. If the count is lower than 200, `ZADD` inserts the current task ID/timestamp.
4. `PEXPIRE` keeps the key bounded.

The Lua script makes the check-and-record operation atomic, preventing concurrent workers from exceeding the limit. The chosen sliding window is more exact than a fixed window, which can allow a burst around a window boundary, and is simpler to reason about for this fixed policy than a token bucket.

If Redis is unavailable, fail closed: retry the task instead of sending unaccounted emails or risking a provider-limit violation. The queued task remains recoverable.

#### Worker Crash Policy

Configure Celery with:

- `task_acks_late=True`
- `task_reject_on_worker_lost=True`
- a Redis `visibility_timeout` longer than the maximum task runtime

If a worker receives `SIGKILL`, an in-flight task has not been acknowledged. Redis makes it visible again after the visibility timeout so another worker can process it. This creates at-least-once delivery; idempotency keys at the provider boundary prevent duplicate visible emails.

#### Tests

Submit 500 jobs and assert:

- every submitted job has a terminal recorded outcome (sent or deliberately dead-lettered);
- no rolling 60-second window exceeds 200 provider-send attempts;
- an intentional transient provider failure retries and later succeeds;
- an exhausted failure is written to the dead-letter stream.

**Exit criteria:** the batch test runs against Redis and proves rate, retry, and no-loss behaviour.

### Phase 4 — Section 3: Multi-Tenant Data Isolation

#### Tenant Context

Resolve the tenant from a trusted subdomain (or a validated JWT tenant claim) in middleware. Set a `ContextVar` at request entry and reset the returned token in `finally` when the request completes.

Use `ContextVar`, not thread-local storage. Async Django requests can interleave on one thread, meaning a thread-local may expose the wrong request's tenant. `ContextVar` preserves context across async task switches.

#### ORM Boundary

Implement a `TenantQuerySet` and `TenantManager` that:

- adds `filter(tenant=current_tenant)` in `get_queryset()`;
- raises a `TenantContextMissing` exception when context is absent, rather than returning global data;
- injects or validates the active tenant in `create()`;
- is configured as both the default and base manager where compatible.

An explicit caller filter for another tenant intersects with the automatic scope and therefore returns no data.

Document the security boundary precisely: a scoped Django manager prevents accidental ORM omissions, but deliberate `raw()` SQL or privileged administrative code is outside that boundary. In a production system, PostgreSQL row-level security should provide defence in depth.

#### Tests

1. Create orders for tenant A and tenant B.
2. Bind tenant A and prove `Order.objects.all()`, `filter()`, `get()`, update, and delete cannot access tenant B rows.
3. Prove an attempt to filter explicitly for tenant B yields no tenant B data.
4. Prove a missing tenant context raises the expected exception.
5. Prove middleware binds and clears context for the complete request lifecycle.

**Exit criteria:** tests demonstrate negative isolation guarantees, including that `.objects.all()` cannot bypass scoping.

### Phase 5 — Section 4: Written Architecture Review

Answer Questions B and C in `ANSWERS.md`, each between 200 and 350 words.

- **Question B - Pagination:** compare deep offset scan cost, duplicate/omitted rows during mutation, and mobile infinite-scroll behaviour with cursor pagination based on a stable indexed ordering field.
- **Question C - File upload security:** cover content-type/extension spoofing, oversized files, dangerous parser payloads, path traversal/unsafe names, and unauthorised file access. Name the Django validation, upload-handler, storage, and permission mechanisms used for each mitigation.

**Exit criteria:** both answers name concrete Django and database mechanisms, plus their trade-offs.

### Phase 6 — Documentation and Final Verification

1. Complete `README.md` with prerequisites, environment setup, Docker startup, migrations, worker commands, tests, and profiler access.
2. Complete `DESIGN.md` with the Celery/Django Q/custom comparison, rate-limiter rationale, atomicity mechanism, Redis failure posture, and SIGKILL handling.
3. Complete `ANSWERS.md` with incident investigation, Section 1 explanation, tenant async-safety explanation, and the two architecture-review answers.
4. Run the full test suite from a clean environment.
5. Confirm no `.env`, API key, password, or other credential is tracked by Git.
6. Optionally record a 5–10 minute demonstration of 100+ queued tasks, live Redis state, throttling, and a retry; add the recording link to the README.

## Quality Gates

| Gate | Evidence |
| --- | --- |
| Correctness | All tests pass from a clean environment. |
| Performance | django-silk before/after query evidence for the order summary. |
| Reliability | 500-job integration test proves rate limiting, retries, DLQ, and accounting. |
| Security | Tenant-isolation tests prove cross-tenant queries fail. |
| Maintainability | Small app boundaries, typed/clear task contracts, concise documentation, and no secrets in the repository. |
| Systems reasoning | DESIGN.md and ANSWERS.md state concrete configuration, ORM, Redis, and failure-handling behaviour. |
