from dataclasses import dataclass
from time import time
from uuid import uuid4


SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return {0, tonumber(oldest[2]) + window - now}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, 0}
"""


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: float


class SlidingWindowRateLimiter:
    """A 200/minute limiter backed by one atomic Redis Lua operation."""

    def __init__(self, redis_client, key: str = "email-rate-limit", limit: int = 200, window_seconds: int = 60):
        self.redis = redis_client
        self.key = key
        self.limit = limit
        self.window_ms = window_seconds * 1000

    def reserve(self, *, now_ms: int | None = None, member: str | None = None) -> RateLimitDecision:
        now_ms = now_ms if now_ms is not None else int(time() * 1000)
        member = member or str(uuid4())
        allowed, retry_after_ms = self.redis.eval(
            SLIDING_WINDOW_LUA,
            1,
            self.key,
            now_ms,
            self.window_ms,
            self.limit,
            member,
        )
        return RateLimitDecision(bool(int(allowed)), max(0, int(retry_after_ms)) / 1000)
