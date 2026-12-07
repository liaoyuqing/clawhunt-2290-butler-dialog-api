"""AI drafts stay hidden until a staff review action approves them."""

from __future__ import annotations

import json
import uuid

import pytest
import redis
from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.domain.review import (
    ReviewConflictError,
    approve_draft,
    edit_and_approve,
    list_pending_drafts,
    reject_draft,
)
from app.models import ButlerEvent, ButlerMessage
from tests.conftest import make_headers
from tests.support import create_session, latest_draft_id, send_message

MISS_QUESTION = "访客怎么预约会议室呀？"


@pytest.fixture(autouse=True)
def _review_threshold(monkeypatch):
    """Keep this file in the draft band so review paths are exercised."""

    monkeypatch.setattr(get_settings(), "butler_kb_threshold", 0.9)


def _create_pending(client, identity, kb):
    session_id, _ = create_session(client, identity)
    response = send_message(client, identity, session_id, MISS_QUESTION)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending_review"
    return session_id, latest_draft_id()


def _event_count() -> int:
    with SessionLocal() as db:
        return int(
            db.scalar(
                select(func.count(ButlerEvent.id)).where(
                    ButlerEvent.event_type == "butler.reply_ready"
                )
            )
            or 0
        )


def test_pending_draft_is_not_visible_and_system_prompt_is_returned(client, identity, kb):
    session_id, draft_id = _create_pending(client, identity, kb)
    with SessionLocal() as db:
        draft = db.get(ButlerMessage, draft_id)
        assert draft is not None
        assert draft.review_status == "pending"
        assert draft.visible_to_member is False
        draft_content = draft.content

    listing = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    assert listing.status_code == 200
    body = listing.json()
    sources = [item["source_type"] for item in body["items"]]
    assert sources == ["member_text", "system_prompt"]
    assert body["items"][1]["content"] == "问题已转交管家团队，审核后回复你"
    assert all(draft_content not in item["content"] for item in body["items"])

    unread = client.get("/api/mini/butler/unread", headers=identity)
    assert unread.json()["unread"] == 0


def test_approve_makes_draft_visible_and_emits_event(client, identity, kb):
    session_id, draft_id = _create_pending(client, identity, kb)
    redis_client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    pubsub = redis_client.pubsub()
    pubsub.subscribe(get_settings().butler_event_channel)
    pubsub.get_message(timeout=1)

    reviewer_id = uuid.uuid4()
    with SessionLocal() as db:
        approved = approve_draft(db, draft_id, reviewer_id=reviewer_id)
        db.commit()
        expected_content = approved.content

    with SessionLocal() as db:
        event = db.scalar(
            select(ButlerEvent).where(ButlerEvent.event_type == "butler.reply_ready")
        )
        assert event is not None
        assert str(event.aggregate_id) == str(draft_id)
        assert event.payload["session_id"] == session_id
        assert event.payload["message_id"] == str(draft_id)

    received = None
    for _ in range(30):
        message = pubsub.get_message(timeout=0.2)
        if message and message.get("type") == "message":
            received = json.loads(message["data"])
            break
    pubsub.close()
    redis_client.close()
    assert received is not None, "butler.reply_ready was not published"
    assert received["event_type"] == "butler.reply_ready"
    assert received["payload"]["message_id"] == str(draft_id)

    unread = client.get("/api/mini/butler/unread", headers=identity)
    assert unread.json()["unread"] == 1

    listing = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    assert listing.status_code == 200
    items = listing.json()["items"]
    draft_items = [item for item in items if item["source_type"] == "ai_draft"]
    assert len(draft_items) == 1
    assert draft_items[0]["content"] == expected_content
    assert draft_items[0]["visible_to_member"] is True

    unread_after = client.get("/api/mini/butler/unread", headers=identity)
    assert unread_after.json()["unread"] == 0

    with SessionLocal() as db:
        approve_draft(db, draft_id, reviewer_id=reviewer_id)
        db.commit()
    assert _event_count() == 1


def test_edit_and_approve_replaces_content_and_masks_contacts(client, identity, kb):
    session_id, draft_id = _create_pending(client, identity, kb)
    edited = "请联系 13900001111 或 member.demo@example.com 预约参观。"
    with SessionLocal() as db:
        original = db.get(ButlerMessage, draft_id).content
        edit_and_approve(db, draft_id, reviewer_id=uuid.uuid4(), content=edited)
        db.commit()
        stored = db.get(ButlerMessage, draft_id)
        assert stored.content == edited
        assert stored.ai_draft["original_content"] == original
        assert stored.meta["edited"] is True

    listing = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    items = listing.json()["items"]
    draft_items = [item for item in items if item["source_type"] == "ai_draft"]
    assert len(draft_items) == 1
    content = draft_items[0]["content"]
    assert "13900001111" not in content
    assert "member.demo@example.com" not in content
    assert content.count("[联系方式已隐藏]") == 2

    with SessionLocal() as db:
        event = db.scalar(select(ButlerEvent))
        assert event is not None
        assert event.payload["review_mode"] == "edit_and_approve"


def test_reject_keeps_draft_hidden_and_emits_no_event(client, identity, kb):
    session_id, draft_id = _create_pending(client, identity, kb)
    reviewer_id = uuid.uuid4()
    with SessionLocal() as db:
        rejected = reject_draft(
            db, draft_id, reviewer_id=reviewer_id, reason="信息不足，需人工跟进"
        )
        db.commit()
        assert rejected.review_status == "rejected"
        assert rejected.visible_to_member is False
        assert rejected.review_note == "信息不足，需人工跟进"

    listing = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    assert all(
        item["source_type"] != "ai_draft" for item in listing.json()["items"]
    )
    assert _event_count() == 0

    with SessionLocal() as db:
        reject_draft(db, draft_id, reviewer_id=reviewer_id)
        db.commit()
        try:
            approve_draft(db, draft_id, reviewer_id=reviewer_id)
        except ReviewConflictError:
            pass
        else:
            raise AssertionError("approving a rejected draft must fail")


def test_review_queue_lists_only_pending_drafts(client, identity, kb):
    first_session, first_draft = _create_pending(client, identity, kb)
    second_identity = make_headers()
    _create_pending(client, second_identity, kb)

    with SessionLocal() as db:
        pending = list_pending_drafts(db, org_id=uuid.UUID(identity["X-Org-Id"]))
        assert len(pending) == 2
        approve_draft(db, first_draft, reviewer_id=uuid.uuid4())
        db.commit()
        pending_after = list_pending_drafts(db, org_id=uuid.UUID(identity["X-Org-Id"]))
        assert len(pending_after) == 1
        assert first_session  # session id kept for clarity of setup
