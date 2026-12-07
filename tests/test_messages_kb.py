"""Reviewed-knowledge direct answers and message validation."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import ButlerMessage, ButlerKnowledge
from app.seed import knowledge_uuid
from app.services.butler_service import get_stub_service
from tests.conftest import DATASET, make_headers
from tests.support import create_session, send_message


def _draft_count() -> int:
    with SessionLocal() as db:
        return int(
            db.scalar(
                select(func.count(ButlerMessage.id)).where(
                    ButlerMessage.source_type == "ai_draft"
                )
            )
            or 0
        )


def test_kb_hit_returns_verbatim_answer_with_citations(client, identity, kb):
    item = kb[0]
    session_id, _ = create_session(client, identity)

    response = send_message(client, identity, session_id, item["question"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "kb_answered"

    butler_messages = [m for m in body["messages"] if m["source_type"] == "kb_answer"]
    assert len(butler_messages) == 1
    answer = butler_messages[0]
    assert answer["content"] == item["answer"]
    assert answer["visible_to_member"] is True
    assert len(answer["citations"]) == 1
    citation = answer["citations"][0]
    assert citation["title"] == item["title"]
    assert citation["category"] == item["category"]
    assert citation["score"] >= get_settings().butler_kb_threshold

    assert _draft_count() == 0


def test_similarity_hit_above_threshold_returns_matched_answer(client, identity, kb):
    item = kb[0]
    question = "访客怎么预约会议室呀？"  # similarity 0.86, above the 0.82 threshold
    get_stub_service().calls.clear()
    session_id, _ = create_session(client, identity)

    response = send_message(client, identity, session_id, question)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "kb_answered"
    answers = [m for m in body["messages"] if m["source_type"] == "kb_answer"]
    assert len(answers) == 1
    assert answers[0]["content"] == item["answer"]
    citation = answers[0]["citations"][0]
    assert citation["knowledge_id"] == str(
        knowledge_uuid(
            uuid.UUID(DATASET["org_id"]),
            uuid.UUID(DATASET["site_id"]),
            item["question"],
        )
    )
    assert citation["score"] >= get_settings().butler_kb_threshold
    assert all(call["method"] != "generate_draft" for call in get_stub_service().calls)
    assert _draft_count() == 0


def test_kb_hit_does_not_call_generation(client, identity, kb):
    item = kb[1]
    session_id, _ = create_session(client, identity)
    response = send_message(client, identity, session_id, item["question"])
    assert response.status_code == 201
    calls = get_stub_service().calls
    assert any(call["method"] == "search_knowledge" for call in calls)
    assert all(call["method"] != "generate_draft" for call in calls)


def test_threshold_override_routes_hit_to_review(client, identity, kb, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "butler_kb_threshold", 1.01)
    session_id, _ = create_session(client, identity)

    response = send_message(client, identity, session_id, kb[0]["question"])
    assert response.status_code == 201
    assert response.json()["status"] == "pending_review"
    assert _draft_count() == 1


def test_unpublished_knowledge_is_not_used(client, identity, kb):
    entry_id = knowledge_uuid(
        uuid.UUID(DATASET["org_id"]),
        uuid.UUID(DATASET["site_id"]),
        kb[2]["question"],
    )
    with SessionLocal() as db:
        entry = db.get(ButlerKnowledge, entry_id)
        assert entry is not None
        entry.status = "draft"
        db.commit()

    session_id, _ = create_session(client, identity)
    response = send_message(client, identity, session_id, kb[2]["question"])
    assert response.status_code == 201
    body = response.json()
    assert body["status"] in {"kb_answered", "pending_review"}
    for message in body["messages"]:
        for citation in message["citations"]:
            assert citation["knowledge_id"] != str(entry_id)
        assert message["content"] != kb[2]["answer"]


def test_low_confidence_question_generates_pending_draft(client, identity, kb):
    get_stub_service().calls.clear()
    session_id, _ = create_session(client, identity)
    response = send_message(
        client, identity, session_id, "请问附近有没有可以带宠物散步的公园？"
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "pending_review"
    assert body.get("handoff") is None
    assert all(item["source_type"] != "ai_draft" for item in body["messages"])
    system_messages = [
        item for item in body["messages"] if item["source_type"] == "system_prompt"
    ]
    assert len(system_messages) == 1
    assert system_messages[0]["content"] == "问题已转交管家团队，审核后回复你"
    assert any(call["method"] == "generate_draft" for call in get_stub_service().calls)

    with SessionLocal() as db:
        draft = db.scalar(
            select(ButlerMessage).where(ButlerMessage.source_type == "ai_draft")
        )
        assert draft is not None
        assert draft.review_status == "pending"
        assert draft.visible_to_member is False
        assert draft.content
    assert _draft_count() == 1

    listing = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    sources = [item["source_type"] for item in listing.json()["items"]]
    assert sources == ["member_text", "system_prompt"]
    unread = client.get("/api/mini/butler/unread", headers=identity)
    assert unread.json()["unread"] == 0


def test_message_length_validation(client, identity):
    session_id, _ = create_session(client, identity)

    empty = send_message(client, identity, session_id, "")
    assert empty.status_code == 422

    too_long = send_message(client, identity, session_id, "测" * 501)
    assert too_long.status_code == 422

    max_length = send_message(client, identity, session_id, "测" * 500)
    assert max_length.status_code == 201, max_length.text


def test_incremental_after_cursor(client, identity, kb):
    session_id, _ = create_session(client, identity)
    first = send_message(client, identity, session_id, kb[0]["question"])
    assert first.status_code == 201

    initial = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    assert initial.status_code == 200
    initial_body = initial.json()
    assert len(initial_body["items"]) == 2
    cursor = initial_body["next_cursor"]
    assert cursor

    empty = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages",
        headers=identity,
        params={"after": cursor},
    )
    assert empty.status_code == 200
    assert empty.json()["items"] == []

    second = send_message(client, identity, session_id, kb[3]["question"])
    assert second.status_code == 201

    incremental = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages",
        headers=identity,
        params={"after": cursor},
    )
    assert incremental.status_code == 200
    body = incremental.json()
    assert len(body["items"]) == 2
    sources = [item["source_type"] for item in body["items"]]
    assert sources == ["member_text", "kb_answer"]
    assert body["items"][0]["content"] != body["items"][1]["content"]


def test_invalid_after_cursor_is_rejected(client, identity):
    session_id, _ = create_session(client, identity)
    response = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages",
        headers=identity,
        params={"after": "not-a-cursor"},
    )
    assert response.status_code == 422


def test_eval_set_all_30_questions_are_answered_verbatim(client, kb):
    for item in kb:
        headers = make_headers()
        session_id, _ = create_session(client, headers)
        response = send_message(client, headers, session_id, item["question"])
        assert response.status_code == 201, (item["question"], response.text)
        body = response.json()
        assert body["status"] == "kb_answered", item["question"]
        answers = [m for m in body["messages"] if m["source_type"] == "kb_answer"]
        assert answers, item["question"]
        assert answers[0]["content"] == item["answer"], item["question"]
