"""Session creation / reuse and ownership checks."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db import SessionLocal
from app.models import ButlerMembership, ButlerSession
from tests.conftest import make_headers
from tests.support import create_session


def test_create_session_stores_entry_context(client):
    headers = make_headers()
    response = client.post(
        "/api/mini/butler/sessions",
        headers=headers,
        json={
            "entry_page": "pages/lobby",
            "entry_context": {"scene": "reception", "source": "scan"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["reused"] is False
    session = body["session"]
    assert session["status"] == "active"
    assert session["entry_page"] == "pages/lobby"
    assert session["entry_context"] == {"scene": "reception", "source": "scan"}

    with SessionLocal() as db:
        row = db.get(ButlerSession, uuid.UUID(session["id"]))
        assert row is not None
        assert row.deleted_at is None
        assert str(row.created_by) == headers["X-Member-Id"]


def test_session_is_reused_and_entry_context_updated(client):
    headers = make_headers()
    first_id, first_reused = create_session(client, headers, entry_page="pages/home")
    assert first_reused is False

    response = client.post(
        "/api/mini/butler/sessions",
        headers=headers,
        json={"entry_page": "pages/space-guide", "entry_context": {"scene": "guide"}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reused"] is True
    assert body["session"]["id"] == first_id
    assert body["session"]["entry_page"] == "pages/space-guide"

    with SessionLocal() as db:
        count = db.query(ButlerSession).filter_by(status="active").count()
        assert count == 1


def test_session_is_per_member(client):
    first = make_headers()
    second = make_headers()
    first_id, _ = create_session(client, first)
    second_id, reused = create_session(client, second)
    assert reused is False
    assert first_id != second_id


def test_missing_member_header_is_rejected(client):
    response = client.post(
        "/api/mini/butler/sessions",
        json={"entry_page": "pages/home", "entry_context": {}},
    )
    assert response.status_code == 401


def test_forged_org_without_membership_is_rejected(client):
    headers = make_headers()
    forged = {**headers, "X-Org-Id": str(uuid.uuid4())}
    response = client.post(
        "/api/mini/butler/sessions",
        headers=forged,
        json={"entry_page": "pages/home", "entry_context": {}},
    )
    assert response.status_code == 403
    assert "not active" in response.json()["detail"]


def test_unknown_member_without_membership_is_rejected(client):
    headers = make_headers(with_membership=False)
    response = client.post(
        "/api/mini/butler/sessions",
        headers=headers,
        json={"entry_page": "pages/home", "entry_context": {}},
    )
    assert response.status_code == 403


def test_inactive_membership_is_rejected(client):
    headers = make_headers()
    with SessionLocal() as db:
        membership = db.scalar(
            select(ButlerMembership).where(
                ButlerMembership.member_id == uuid.UUID(headers["X-Member-Id"]),
                ButlerMembership.org_id == uuid.UUID(headers["X-Org-Id"]),
                ButlerMembership.site_id == uuid.UUID(headers["X-Site-Id"]),
            )
        )
        assert membership is not None
        membership.status = "disabled"
        db.commit()

    response = client.post(
        "/api/mini/butler/sessions",
        headers=headers,
        json={"entry_page": "pages/home", "entry_context": {}},
    )
    assert response.status_code == 403


def test_non_uuid_identity_header_is_rejected(client):
    headers = make_headers()
    headers["X-Member-Id"] = "not-a-uuid"
    response = client.post(
        "/api/mini/butler/sessions",
        headers=headers,
        json={"entry_page": "pages/home", "entry_context": {}},
    )
    assert response.status_code == 403
    assert "invalid X-Member-Id" in response.json()["detail"]


def test_foreign_session_is_not_visible(client):
    owner = make_headers()
    intruder = make_headers()
    session_id, _ = create_session(client, owner)

    response = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=intruder
    )
    assert response.status_code == 404
    response = client.post(
        f"/api/mini/butler/sessions/{session_id}/messages",
        headers=intruder,
        json={"content": "测试越权"},
    )
    assert response.status_code == 404


def test_oversized_entry_context_is_rejected(client):
    response = client.post(
        "/api/mini/butler/sessions",
        headers=make_headers(),
        json={"entry_page": "pages/home", "entry_context": {"blob": "x" * 2001}},
    )
    assert response.status_code == 422


def test_non_object_entry_context_is_rejected(client):
    response = client.post(
        "/api/mini/butler/sessions",
        headers=make_headers(),
        json={"entry_page": "pages/home", "entry_context": "not-an-object"},
    )
    assert response.status_code == 422
