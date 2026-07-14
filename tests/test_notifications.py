from collections import defaultdict, deque

from apps.notifications.limiter import SlidingWindowRateLimiter
from apps.notifications.services import EmailJob, RedisStreamDeadLetterQueue, TransientEmailError
from apps.notifications.tasks import enqueue_transactional_email


class FakeRedis:
    """Small deterministic Redis contract fake for Lua limiter and Stream tests."""

    def __init__(self):
        self.windows = defaultdict(list)
        self.streams = defaultdict(list)

    def eval(self, _script, _keys, key, now, window, limit, member):
        entries = [(score, value) for score, value in self.windows[key] if score > int(now) - int(window)]
        self.windows[key] = entries
        if len(entries) >= int(limit):
            oldest = min(score for score, _value in entries)
            return [0, oldest + int(window) - int(now)]
        self.windows[key].append((int(now), str(member)))
        return [1, 0]

    def xadd(self, stream, fields):
        self.streams[stream].append(fields)
        return f"{len(self.streams[stream])}-0"


class RecordingProvider:
    def __init__(self, fail_once_job_id=None):
        self.fail_once_job_id = fail_once_job_id
        self.failed = set()
        self.sent_at = []

    def send(self, job, now):
        if job.job_id == self.fail_once_job_id and job.job_id not in self.failed:
            self.failed.add(job.job_id)
            raise TransientEmailError("intentional provider timeout")
        self.sent_at.append(now)


class RecordingTask:
    def __init__(self):
        self.payloads = []

    def delay(self, payload):
        self.payloads.append(payload)


def test_500_jobs_are_accounted_for_rate_limited_and_retried():
    redis = FakeRedis()
    limiter = SlidingWindowRateLimiter(redis, limit=200, window_seconds=60)
    jobs = [EmailJob.new(recipient=f"{number}@example.test", subject="receipt", body="ok") for number in range(500)]
    task = RecordingTask()
    for job in jobs:
        enqueue_transactional_email(job, task=task)
    assert {payload["job_id"] for payload in task.payloads} == {job.job_id for job in jobs}

    provider = RecordingProvider(fail_once_job_id=jobs[0].job_id)
    pending = deque((job, 0) for job in jobs)
    sent = set()
    now_ms = 0

    # This is the same requeue behaviour the Celery task uses: reserve, then retry
    # with the limiter's computed delay rather than sleeping a worker process.
    while pending:
        round_size = len(pending)
        next_round = deque()
        for _ in range(round_size):
            job, attempts = pending.popleft()
            decision = limiter.reserve(now_ms=now_ms, member=f"{job.job_id}:{attempts}")
            if not decision.allowed:
                next_round.append((job, attempts))
                continue
            try:
                provider.send(job, now_ms)
                sent.add(job.job_id)
            except TransientEmailError:
                next_round.append((job, attempts + 1))
        pending.extend(next_round)
        now_ms += 60_000

    assert sent == {job.job_id for job in jobs}
    assert provider.failed == {jobs[0].job_id}
    # At most 200 provider attempts happened in every 60-second processing window.
    attempts_by_window = defaultdict(int)
    for attempted_at in provider.sent_at:
        attempts_by_window[attempted_at // 60_000] += 1
    assert max(attempts_by_window.values()) <= 200


def test_permanently_failed_job_is_written_to_redis_stream():
    redis = FakeRedis()
    dead_letters = RedisStreamDeadLetterQueue(redis)
    job = EmailJob.new(recipient="failed@example.test", subject="alert", body="body")
    dead_letters.publish(job, RuntimeError("provider rejected message"), attempts=6)

    message = redis.streams[dead_letters.stream_name][0]
    assert message["job_id"] == job.job_id
    assert message["attempts"] == "6"
