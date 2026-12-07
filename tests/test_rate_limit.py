"""Per-member message rate limit (10 per minute)."""

from __future__ import annotations

from app.config import get_settings
from tests.conftest import make_headers
from tests.support import create_session, send_message

QUESTION = "我想咨询共享办公区的使用安排，第 {index} 条。"


def test_eleventh_message_in_window_returns_429(client, identity, monkeypatch):
    frozen = 1765000000.0
    monkeypatch.setattr("app.rate_limit.time.time", lambda: frozen)

    session_id, _ = create_session(client, identity)
    for index in range(1, 11):
        response = send_message(client, identity, session_id, QUESTION.format(index=index))
        assert response.status_code == 201, response.text
        assert response.headers["X-RateLimit-Remaining"] == str(10 - index)

    blocked = send_message(client, identity, session_id, QUESTION.format(index=11))
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "rate limit" in blocked.json()["detail"]


def test_rate_limit_is_per_member(client, identity):
    session_id, _ = create_session(client, identity)
    for index in range(1, 4):
        assert send_message(client, identity, session_id, QUESTION.format(index=index)).status_code == 201

    other = make_headers()
    other_session, _ = create_session(client, other)
    response = send_message(client, other, other_session, QUESTION.format(index=1))
    assert response.status_code == 201


def test_default_limit_is_ten_per_minute():
    settings = get_settings()
    assert settings.butler_rate_limit_per_minute == 10
    assert settings.butler_rate_limit_window_seconds == 60
