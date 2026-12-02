"""Fixed-window rate limits ("too many attempts").

Stored in Redis when REDIS_URL is set, otherwise in PostgreSQL (table `rate_limits`), so
small deployments need no Redis. Each count is saved immediately in its own transaction:
a request that later fails or rolls back can never undo its attempt being counted.
Keys are hashed, so emails and IP addresses are not stored as plain text.
"""

import hashlib
import random
from functools import lru_cache

from sqlalchemy import text

from app.core.config import get_settings


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Too many attempts")
        self.retry_after = retry_after


def _key(scope: str, value: str) -> str:
    digest = hashlib.sha256(value.lower().encode()).hexdigest()[:32]
    return f"rl:{scope}:{digest}"


def using_redis() -> bool:
    return bool(get_settings().redis_url)


@lru_cache
def get_redis():
    import redis

    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)


# --- Redis ---------------------------------------------------------------------------------


def _hit_redis(key: str, window_seconds: int) -> tuple[int, int]:
    r = get_redis()
    pipe = r.pipeline()
    pipe.incr(key)
    pipe.expire(key, window_seconds, nx=True)
    count, _ = pipe.execute()
    return int(count), max(int(r.ttl(key)), 1)


# --- PostgreSQL ----------------------------------------------------------------------------

_HIT_SQL = text(
    """
    INSERT INTO rate_limits (key, count, window_ends)
    VALUES (:key, 1, now() + make_interval(secs => :window))
    ON CONFLICT (key) DO UPDATE SET
      count = CASE WHEN rate_limits.window_ends <= now() THEN 1 ELSE rate_limits.count + 1 END,
      window_ends = CASE WHEN rate_limits.window_ends <= now()
                         THEN EXCLUDED.window_ends ELSE rate_limits.window_ends END
    RETURNING count, GREATEST(1, CEIL(EXTRACT(EPOCH FROM window_ends - now())))::int
    """
)


def _hit_database(key: str, window_seconds: int) -> tuple[int, int]:
    from app.core.database import get_engine

    with get_engine().begin() as conn:  # own transaction, committed straight away
        count, retry = conn.execute(_HIT_SQL, {"key": key, "window": window_seconds}).one()
        if random.random() < 0.01:  # tidy up old windows now and then  # noqa: S311
            conn.execute(text("DELETE FROM rate_limits WHERE window_ends < now()"))
    return int(count), int(retry)


# --- Public API ----------------------------------------------------------------------------


def hit(scope: str, value: str, *, limit: int, window_seconds: int) -> None:
    """Count one attempt. Raise RateLimited once `limit` is exceeded in the window."""
    key = _key(scope, value)
    if using_redis():
        count, retry = _hit_redis(key, window_seconds)
    else:
        count, retry = _hit_database(key, window_seconds)
    if count > limit:
        raise RateLimited(retry_after=retry)


def reset(scope: str, value: str) -> None:
    key = _key(scope, value)
    if using_redis():
        get_redis().delete(key)
    else:
        from app.core.database import get_engine

        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM rate_limits WHERE key = :k"), {"k": key})


def clear_all() -> None:
    """Tests only: forget every counter."""
    if using_redis():
        get_redis().flushdb()
    else:
        from app.core.database import get_engine

        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM rate_limits"))
