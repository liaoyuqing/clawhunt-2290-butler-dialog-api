"""Small helpers shared by API tests."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import ButlerMessage

SESSION_URL = "/api/mini/butler/sessions"


def create_session(
    client: TestClient,
    headers: dict[str, str],
    *,
    entry_page: str = "pages/home",
    entry_context: dict[str, Any] | None = None,
) -> tuple[str, bool]:
    response = client.post(
        SESSION_URL,
        headers=headers,
        json={
            "entry_page": entry_page,
            "entry_context": entry_context or {"scene": "home"},
        },
    )
    assert response.status_code in (200, 201), response.text
    body = response.json()
    return body["session"]["id"], body["reused"]


def send_message(
    client: TestClient,
    headers: dict[str, str],
    session_id: str,
    content: str,
):
    return client.post(
        f"{SESSION_URL}/{session_id}/messages",
        headers=headers,
        json={"content": content},
    )


def latest_draft_id() -> uuid.UUID:
    with SessionLocal() as db:
        draft = (
            db.query(ButlerMessage)
            .filter(ButlerMessage.source_type == "ai_draft")
            .order_by(ButlerMessage.created_at.desc())
            .first()
        )
        assert draft is not None, "expected an ai_draft row"
        return draft.id
