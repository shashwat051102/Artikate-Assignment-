from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4


class TransientEmailError(Exception):
    pass


class PermanentEmailError(Exception):
    pass


class EmailProvider(Protocol):
    def send(self, *, recipient: str, subject: str, body: str, idempotency_key: str) -> None: ...


@dataclass(frozen=True)
class EmailJob:
    recipient: str
    subject: str
    body: str
    idempotency_key: str
    job_id: str

    @classmethod
    def new(cls, *, recipient: str, subject: str, body: str) -> "EmailJob":
        return cls(recipient, subject, body, str(uuid4()), str(uuid4()))

    def payload(self) -> dict[str, str]:
        return asdict(self)


class RedisStreamDeadLetterQueue:
    stream_name = "email-dead-letter"

    def __init__(self, redis_client):
        self.redis = redis_client

    def publish(self, job: EmailJob, error: Exception, attempts: int) -> None:
        self.redis.xadd(self.stream_name, {
            "job_id": job.job_id,
            "recipient": job.recipient,
            "error": str(error),
            "attempts": str(attempts),
            "failed_at": datetime.now(UTC).isoformat(),
        })
