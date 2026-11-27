import hashlib
import time

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import RateLimitedError, ServiceUnavailableError

logger = structlog.get_logger(__name__)


def hashed_key_part(value: str) -> str:
    """Hash identifiers such as email addresses before using them in Redis keys, so
    personal data never sits in the cache in plain text."""
    return hashlib.sha256(value.encode()).hexdigest()[:32]


class RateLimiter:
    """Fixed-window counter in Redis.

    Fixed windows allow up to twice the limit across a window boundary; that is an
    acceptable trade for login throttling, and far simpler than a sliding log.
    """

    def __init__(self, redis: Redis, *, prefix: str = "ratelimit") -> None:
        self._redis = redis
        self._prefix = prefix

    async def hit(self, key: str, *, limit: int, window_seconds: int, fail_open: bool) -> None:
        """Count one attempt and raise `RateLimitedError` once `limit` is exceeded.

        `fail_open` decides what happens when Redis is unreachable: allow the request
        (availability matters more, e.g. login) or refuse it (the limit protects
        something costly, e.g. LLM spend).
        """
        now = int(time.time())
        window_index = now // window_seconds
        redis_key = f"{self._prefix}:{key}:{window_index}"

        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(redis_key)
                pipe.expire(redis_key, window_seconds, nx=True)
                count, _ = await pipe.execute()
        except RedisError as exc:
            logger.error("rate_limiter_unavailable", key=key, error=repr(exc), fail_open=fail_open)
            if fail_open:
                return
            raise ServiceUnavailableError("Rate limiting is temporarily unavailable.") from exc

        if count > limit:
            retry_after = (window_index + 1) * window_seconds - now
            logger.warning("rate_limited", key=key, limit=limit, window_seconds=window_seconds)
            raise RateLimitedError(retry_after_seconds=max(retry_after, 1))
