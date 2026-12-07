"""Money-related questions never reach AI generation."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import ButlerMessage
from app.services.butler_service import get_stub_service
from tests.support import create_session, send_message

MONEY_QUESTIONS = [
    "请问你们这边的费用是怎么规定的？",
    "这个工位的价格包含哪些内容？",
    "一个工位一个月多少钱？",
    "可以给我一份正式报价吗？",
    "入驻合同一般签多久？",
    "可以开具发票吗？",
]


@pytest.mark.parametrize("question", MONEY_QUESTIONS)
def test_money_question_is_handed_off_without_generation(client, identity, question):
    get_stub_service().calls.clear()
    session_id, _ = create_session(client, identity)
    response = send_message(client, identity, session_id, question)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "handoff_required"
    assert body["handoff"]["required"] is True
    assert body["handoff"]["options"] == [{"type": "handoff", "label": "转人工"}]

    system_messages = [
        item for item in body["messages"] if item["source_type"] == "system_prompt"
    ]
    assert len(system_messages) == 1
    assert "转人工" in system_messages[0]["content"]

    assert get_stub_service().calls == []

    with SessionLocal() as db:
        drafts = int(
            db.scalar(
                select(func.count(ButlerMessage.id)).where(
                    ButlerMessage.source_type == "ai_draft"
                )
            )
            or 0
        )
    assert drafts == 0


def test_low_similarity_money_question_still_does_not_generate(client, identity):
    """A money keyword wins even when knowledge similarity is near zero."""

    get_stub_service().calls.clear()
    session_id, _ = create_session(client, identity)
    response = send_message(
        client, identity, session_id, "附近有宠物公园吗，费用怎么算？"
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "handoff_required"
    assert body["handoff"]["required"] is True
    assert get_stub_service().calls == []

    with SessionLocal() as db:
        drafts = int(
            db.scalar(
                select(func.count(ButlerMessage.id)).where(
                    ButlerMessage.source_type == "ai_draft"
                )
            )
            or 0
        )
    assert drafts == 0
