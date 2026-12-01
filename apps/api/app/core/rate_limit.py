"""Simple fixed-window rate limits stored in Redis."""

import hashlib
from functools import lru_cache

import redis

from app.core.config import get_settings


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Too many attempts")
        self.retry_after = retry_after


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)


def _key(scope: str, value: str) -> str:
    # Hash the value so emails/IPs are not stored in Redis as plain text.
    digest = hashlib.sha256(value.lower().encode()).hexdigest()[:32]
    return f"rl:{scope}:{digest}"


def hit(scope: str, value: str, *, limit: int, window_seconds: int) -> None:
    """Count one attempt. Raise RateLimited once `limit` is exceeded in the window."""
    r = get_redis()
    key = _key(scope, value)
    pipe = r.pipeline()
    pipe.incr(key)
    pipe.expire(key, window_seconds, nx=True)
    count, _ = pipe.execute()
    if int(count) > limit:
        ttl = r.ttl(key)
        raise RateLimited(retry_after=max(int(ttl), 1))


def reset(scope: str, value: str) -> None:
    get_redis().delete(_key(scope, value))
