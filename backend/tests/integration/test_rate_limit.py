import pytest
from redis.asyncio import Redis

from app.core.errors import RateLimitedError, ServiceUnavailableError
from app.core.rate_limit import RateLimiter, hashed_key_part

pytestmark = pytest.mark.integration


async def test_allows_up_to_the_limit_then_refuses(redis_client: Redis) -> None:
    limiter = RateLimiter(redis_client)

    for _ in range(3):
        await limiter.hit("login:ip:1.2.3.4", limit=3, window_seconds=60, fail_open=False)

    with pytest.raises(RateLimitedError) as caught:
        await limiter.hit("login:ip:1.2.3.4", limit=3, window_seconds=60, fail_open=False)
    assert 1 <= caught.value.retry_after_seconds <= 60
    assert caught.value.headers == {"Retry-After": str(caught.value.retry_after_seconds)}


async def test_keys_are_counted_independently(redis_client: Redis) -> None:
    limiter = RateLimiter(redis_client)

    await limiter.hit("a", limit=1, window_seconds=60, fail_open=False)
    await limiter.hit("b", limit=1, window_seconds=60, fail_open=False)


async def test_counters_expire_with_the_window(redis_client: Redis) -> None:
    await RateLimiter(redis_client).hit("ttl", limit=5, window_seconds=60, fail_open=False)

    (key,) = await redis_client.keys("ratelimit:ttl:*")
    assert 0 < await redis_client.ttl(key) <= 60


def _unreachable_redis() -> Redis:
    # Port 1 refuses connections immediately, simulating a Redis outage.
    return Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)


async def test_fail_open_allows_requests_when_redis_is_down() -> None:
    redis = _unreachable_redis()
    try:
        await RateLimiter(redis).hit("k", limit=1, window_seconds=60, fail_open=True)
    finally:
        await redis.aclose()


async def test_fail_closed_refuses_requests_when_redis_is_down() -> None:
    redis = _unreachable_redis()
    try:
        with pytest.raises(ServiceUnavailableError):
            await RateLimiter(redis).hit("k", limit=1, window_seconds=60, fail_open=False)
    finally:
        await redis.aclose()


def test_identifiers_are_hashed_before_use_in_keys() -> None:
    hashed = hashed_key_part("ada@example.example")
    assert "ada" not in hashed
    assert hashed == hashed_key_part("ada@example.example")
