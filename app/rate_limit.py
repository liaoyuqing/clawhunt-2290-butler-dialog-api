"""Per-member fixed-window rate limit backed by Redis.

The contract is at most 10 messages per member per minute; a fixed one-minute
window is sufficient and cheap. Redis is authoritative across API instances; a
process-local fallback keeps a single-node development setup usable when Redis
is down (logged, not silent).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import NamedTuple

import redis

from app.config import get_settings

logger = logging.getLogger(__name__)


class RateLimitResult(NamedTuple):
    allowed: bool
    remaining: int
    retry_after: int
    limit: int


class RateLimiter:
    def __init__(
        self,
        redis_url: str,
        *,
        limit: int,
        window_seconds: int = 60,
        prefix: str = "butler:rl",
        client: redis.Redis | None = None,
    ) -> None:
        # client is injectable so offline unit tests can supply an in-memory
        # stand-in without opening a socket.
        self._client = client or redis.Redis.from_url(redis_url, decode_responses=True)
        self._limit = limit
        self._window = window_seconds
        self._prefix = prefix
        self._memory: dict[str, tuple[int, int]] = {}
        self._memory_lock = threading.Lock()
        self._redis_warned = False

    def _redis_check(self, member_id: uuid.UUID) -> RateLimitResult:
        now = int(time.time())
        window_id = now // self._window
        key = f"{self._prefix}:{member_id}:{window_id}"
        pipe = self._client.pipeline()
        pipe.incr(key)
        pipe.expire(key, self._window + 1)
        count = int(pipe.execute()[0])
        retry_after = max(1, self._window - (now % self._window))
        return RateLimitResult(
            allowed=count <= self._limit,
            remaining=max(0, self._limit - count),
            retry_after=retry_after,
            limit=self._limit,
        )

    def _memory_check(self, member_id: uuid.UUID) -> RateLimitResult:
        now = int(time.time())
        window_id = now // self._window
        key = str(member_id)
        with self._memory_lock:
            stored_window, count = self._memory.get(key, (window_id, 0))
            if stored_window != window_id:
                count = 0
            count += 1
            self._memory[key] = (window_id, count)
            if len(self._memory) > 5000:
                self._memory = {k: v for k, v in self._memory.items() if v[0] == window_id}
        retry_after = max(1, self._window - (now % self._window))
        return RateLimitResult(
            allowed=count <= self._limit,
            remaining=max(0, self._limit - count),
            retry_after=retry_after,
            limit=self._limit,
        )

    def check(self, member_id: uuid.UUID) -> RateLimitResult:
        try:
            return self._redis_check(member_id)
        except redis.RedisError as exc:
            if not self._redis_warned:
                logger.warning("rate-limit Redis unavailable, using process fallback: %s", exc)
                self._redis_warned = True
            return self._memory_check(member_id)


_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        settings = get_settings()
        _limiter = RateLimiter(
            settings.redis_url,
            limit=settings.butler_rate_limit_per_minute,
            window_seconds=settings.butler_rate_limit_window_seconds,
            prefix=settings.butler_rate_limit_prefix,
        )
    return _limiter
