# Artikate Backend Assessment

This repository implements every required section of the Backend Developer Assessment:

1. An investigated and profiled Django N+1 regression in the order-summary API.
2. A Celery + Redis transactional-email queue with atomic rate limiting, retries, worker recovery configuration, and a dead-letter stream.
3. Automatic, async-safe tenant scoping at the Django ORM boundary.
4. Two written architecture reviews.

The required reasoning is in [ANSWERS.md](ANSWERS.md), and the queue design is in [DESIGN.md](DESIGN.md).

## Quick start

Prerequisites: Python 3.12+ and Docker Desktop (for PostgreSQL, Redis, the web process, and a Celery worker).

```powershell
Copy-Item .env.example .env
docker compose up --build
```

This starts PostgreSQL, Redis, Django at `http://localhost:8000`, and a Celery worker. The web container applies migrations before it starts. The profiler UI is available at `http://localhost:8000/silk/`.

To stop the local stack:

```powershell
docker compose down
```

## Run tests locally

The test suite uses SQLite and a deterministic Redis contract fake, so it does not require Docker to run.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -q
python manage.py check
```

To execute the suite in the container image instead:

```powershell
docker compose run --rm web python -m pytest -q
```

## Demonstrate the queue manually

With the stack running, enqueue a job from a second terminal:

```powershell
docker compose exec web python manage.py shell
```

```python
from apps.notifications.services import EmailJob
from apps.notifications.tasks import send_transactional_email

job = EmailJob.new(recipient="customer@example.test", subject="Order confirmed", body="Thank you")
send_transactional_email.delay(job.payload())
```

Inspect the broker and dead-letter stream:

```powershell
docker compose exec redis redis-cli KEYS '*'
docker compose exec redis redis-cli XRANGE email-dead-letter - +
```

The rate limiter key is `email-rate-limit`. It enforces 200 reservations in every rolling 60-second window; deferred tasks use Celery retries rather than blocking a worker with `sleep`.

## Important design boundaries

- The email provider is deliberately represented by `ConsoleEmailProvider`. Replace only that adapter to integrate a real provider; preserve the supplied idempotency key.
- Tenant isolation is fail-closed: a query on `Order` or `Customer` without a bound tenant raises `TenantContextMissing`.
- The assessment uses ORM-level enforcement. In a production multi-tenant system, add PostgreSQL row-level security to protect against raw SQL and privileged operational paths as a second boundary.
- No credentials are committed. Copy `.env.example` for local overrides.

## Submission checklist

- [x] README with local setup and test instructions
- [x] `DESIGN.md` with Section 2 architecture decisions
- [x] `ANSWERS.md` with labelled written responses
- [x] django-silk configured and profiler query evidence included
- [x] Tests for performance, queue behaviour, and tenant isolation
- [x] No `.env` or credentials tracked
- [x] Optional queue recording: https://www.loom.com/share/5f9f7069e84c423d9715200a302fed60

# Artikate-Assignment-
