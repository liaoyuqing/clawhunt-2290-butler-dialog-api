"""Rate limit window with an in-memory Redis stand-in."""

from __future__ import annotations

import uuid

import pytest

from app.rate_limit import RateLimiter
from tests.offline.support import FakeRedis


def test_eleventh_message_in_window_is_blocked(monkeypatch):
    monkeypatch.setattr("app.rate_limit.time.time", lambda: 1765000000.0)
    limiter = RateLimiter(
        "redis://unused", limit=10, window_seconds=60, client=FakeRedis()
    )
    member = uuid.uuid4()
    for index in range(1, 11):
        result = limiter.check(member)
        assert result.allowed is True
        assert result.remaining == 10 - index
    blocked = limiter.check(member)
    assert blocked.allowed is False
    assert blocked.remaining == 0
    assert blocked.retry_after >= 1


def test_limit_is_per_member(monkeypatch):
    monkeypatch.setattr("app.rate_limit.time.time", lambda: 1765000000.0)
    limiter = RateLimiter(
        "redis://unused", limit=10, window_seconds=60, client=FakeRedis()
    )
    first = uuid.uuid4()
    second = uuid.uuid4()
    for _ in range(10):
        assert limiter.check(first).allowed is True
    assert limiter.check(first).allowed is False
    assert limiter.check(second).allowed is True
