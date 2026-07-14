# Written Answers

## Section 1 - Incident investigation and diagnosis

### Investigation log

1. I would first reproduce the dashboard call for two controlled accounts: one with a small order history and one with more than 200 orders. This separates data-volume behaviour from a total outage and confirms the reported threshold. I would record p50/p95 response time and status code.
2. Next, I would check the deployment's application logs, database connection pool saturation, database CPU, and slow-query log. The view did not change, so I would specifically compare dependency and serializer versions, middleware, model metadata, and query behaviour between the deployment revisions before assuming the database index disappeared.
3. I would enable django-silk for the request and inspect the SQL timeline and query count. A repeated pattern such as `SELECT customer ... WHERE id = ?` and `SELECT ... FROM order_item WHERE order_id = ?` once per order is decisive evidence of an ORM relation-loading problem.
4. I would run `EXPLAIN (ANALYZE, BUFFERS)` on the base order query only after identifying the query shape. A missing index normally makes one query slower; it does not normally produce hundreds of nearly identical queries. I would also inspect cache hit/miss logs, but would not call a cache invalidation problem the root cause without evidence.

### Root cause and fix

The root-cause category is **N+1 querying**, caused by Django's lazy relationship loading. The deliberately broken `broken_summary` view evaluates an `Order` queryset, then accesses `order.customer`, calls `order.items.count()`, and iterates `order.items.all()` for every result. Those relation accesses are not populated in the base queryset, so Django runs a customer query and two item queries for each order. With 200 orders that is approximately 601 queries, which can easily accumulate into a 30-second request under normal database latency and connection contention.

The fixed `summary` view uses `select_related("customer")`, which includes the single-valued `ForeignKey` in the initial SQL join and hydrates `order.customer` without another query. It uses `Prefetch("items")`, which retrieves all matching `OrderItem` rows in one additional query and associates them with the orders in Python. The `Sum()`/`ExpressionWrapper()` annotation calculates order totals in SQL. The resulting query count is constant rather than proportional to order count.

Profiler evidence is documented in [`docs/silk-evidence.md`](docs/silk-evidence.md). django-silk is installed, added to `INSTALLED_APPS`, added as `SilkyMiddleware`, and exposed at `/silk/`.

## Section 2 - SIGKILL handling

With `task_acks_late=True`, Celery acknowledges a task after the task function returns rather than when the worker reserves it. If the worker receives `SIGKILL` while `send_transactional_email` is running, it cannot send an acknowledgement. `task_reject_on_worker_lost=True` tells Celery to reject/requeue work associated with a lost child rather than treating it as completed; the Redis transport's `visibility_timeout` also returns an unacknowledged message to the queue after the timeout. `task_acks_on_failure_or_timeout=False` avoids acknowledging certain failed executions before retry policy can act.

The result is at-least-once delivery. A task may run again after a crash that occurred after the provider accepted the request but before Celery acknowledged it. This implementation passes a stable `idempotency_key` to the provider adapter, so a real provider integration should make the second request a no-op. The task must be idempotent because exactly-once processing cannot be guaranteed by a broker acknowledgement alone.

## Section 3 - Async tenant context failure modes

A `threading.local()` tenant value is tied to an OS thread, not to an individual coroutine. In async Django, two requests may run on the same thread and suspend at `await` points. Request A can set the thread-local, yield, request B can set a different tenant, and request A can resume observing B's context. Thread reuse can also retain stale state if cleanup is missed. Either failure is a cross-tenant data disclosure risk.

This project uses Python's `contextvars.ContextVar` instead. A context variable is copied and restored with async execution context, so each coroutine sees its own tenant binding. `TenantContextMiddleware` obtains the tenant from the request subdomain, stores the token returned by `set_current_tenant_id`, and resets that exact token in `finally`. The `TenantManager.get_queryset()` calls `get_current_tenant_id()` before adding `filter(tenant_id=...)`; when there is no context it raises `TenantContextMissing` rather than returning all rows. This is intentionally fail-closed. `default_manager_name` and `base_manager_name` both point to the scoped manager so `.objects.all()` and the model base manager do not accidentally become unscoped access paths.

ORM scoping does not make deliberate `Model.objects.raw()` SQL safe, nor should it be the only production boundary. PostgreSQL Row-Level Security using a transaction-local tenant setting is the appropriate database-layer defence in depth for raw SQL, admin operations, and future code paths.

## Section 4 - Question B: Pagination trade-offs

Offset pagination maps naturally to `LIMIT` and `OFFSET`: a client can request `?page=24&page_size=50`, calculate page counts, and jump directly to a known page. It is an acceptable choice for a small, stable admin listing. At scale, however, PostgreSQL still has to walk and discard the preceding offset rows before returning a deep page. An index can help the ordered scan but does not remove the discard cost. It also has no stable position while the data changes: an insertion before the offset can duplicate a record on the next page, while a deletion can skip one. This is visibly poor for a mobile infinite scroll.

Cursor pagination uses the ordered values of the last row, commonly `(created_at, id)`, as the next-page position. A Django REST Framework `CursorPagination` subclass should set a deterministic ordering such as `("-created_at", "-id")`, with a matching composite database index. The next query becomes a keyset predicate, for example `WHERE (created_at, id) < (...) ORDER BY created_at DESC, id DESC LIMIT 50`, so it can seek from the cursor rather than discard all earlier records. It also avoids most duplicate/skip behaviour during inserts because the cursor describes a position, although updates to the ordering field can still move a row.

I would choose cursor pagination for an append-heavy feed or mobile infinite scroll, where stable sequential traversal and deep-page performance matter more than random access and an exact total count. I would choose offset pagination for a bounded, sortable internal screen where users need direct page jumps and accept that its cost and mutation semantics deteriorate at large offsets.

## Section 4 - Question C: File upload security

First, a client can spoof a filename extension or `Content-Type`, uploading executable or HTML content as `invoice.pdf`. I would use `FileExtensionValidator` only as a user-experience check, then inspect bytes with a server-side MIME detector and parse/validate the expected format before accepting it. The browser-provided MIME header is not authoritative. Second, an oversized body or decompression bomb can exhaust memory, disk, or parser CPU. Configure `DATA_UPLOAD_MAX_MEMORY_SIZE`, `FILE_UPLOAD_MAX_MEMORY_SIZE`, size validation in the form/serializer, and reject archive formats or enforce expansion limits before processing.

Third, a malicious image/PDF can exploit a parser or image library. Treat upload processing as untrusted: use a narrow allow-list of formats, call a maintained parser, set decode dimension/page limits, and queue expensive processing outside the request. Django's `TemporaryFileUploadHandler` avoids holding large files wholly in process memory, but does not make parsing safe by itself. Fourth, path traversal filenames such as `../../settings.py` can overwrite or expose data if used as a storage path. Ignore the client path, generate a UUID server-side name in `upload_to`, and use Django's storage API rather than concatenating file-system paths.

Fifth, an attacker can retrieve another user's upload by guessing a media URL. Store an owner/tenant foreign key, enforce object-level permissions in the download view before reading the file, and use a private storage backend rather than exposing sensitive uploads through `MEDIA_URL`. I would also serve downloads with a safe `Content-Disposition: attachment` policy to reduce stored-XSS execution in the application origin.
