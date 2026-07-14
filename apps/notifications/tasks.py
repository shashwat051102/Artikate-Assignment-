import logging

import redis
from celery import shared_task
from django.conf import settings

from .limiter import SlidingWindowRateLimiter
from .services import EmailJob, PermanentEmailError, RedisStreamDeadLetterQueue, TransientEmailError

logger = logging.getLogger(__name__)


class ConsoleEmailProvider:
    """Replace this adapter with the production provider; it preserves idempotency keys."""

    def send(self, *, recipient: str, subject: str, body: str, idempotency_key: str) -> None:
        logger.info("email_sent", extra={"recipient": recipient, "idempotency_key": idempotency_key})


def redis_client():
    return redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def email_provider() -> ConsoleEmailProvider:
    return ConsoleEmailProvider()


def enqueue_transactional_email(job, *, task=None):
    """Small application-facing boundary that publishes exactly one Celery job."""
    task = task or send_transactional_email
    return task.delay(job.payload())


@shared_task(bind=True, max_retries=5, name="notifications.send_transactional_email")
def send_transactional_email(self, payload: dict[str, str]):
    """At-least-once Celery task with backoff, rate reservation, and a Redis DLQ."""
    job = EmailJob(**payload)
    client = redis_client()
    dead_letters = RedisStreamDeadLetterQueue(client)
    try:
        decision = SlidingWindowRateLimiter(client).reserve(member=job.job_id)
        if not decision.allowed:
            raise self.retry(countdown=max(1, decision.retry_after_seconds))
        email_provider().send(
            recipient=job.recipient,
            subject=job.subject,
            body=job.body,
            idempotency_key=job.idempotency_key,
        )
        return {"status": "sent", "job_id": job.job_id}
    except TransientEmailError as exc:
        if self.request.retries >= self.max_retries:
            dead_letters.publish(job, exc, self.request.retries + 1)
            return {"status": "dead_lettered", "job_id": job.job_id}
        countdown = min(300, (2 ** self.request.retries))
        raise self.retry(exc=exc, countdown=countdown)
    except PermanentEmailError as exc:
        dead_letters.publish(job, exc, self.request.retries + 1)
        return {"status": "dead_lettered", "job_id": job.job_id}
