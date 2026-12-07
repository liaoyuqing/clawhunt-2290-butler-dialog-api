"""Contact details are masked before content reaches the member."""

from __future__ import annotations

import uuid

from app.config import get_settings
from app.domain.review import edit_and_approve
from app.db import SessionLocal
from app.security import CONTACT_PLACEHOLDER, mask_contacts
from tests.support import create_session, latest_draft_id, send_message


def test_mask_contacts_unit():
    text = "手机 13900001111，邮箱 member.demo@example.com，微信：demo_member_01"
    masked, count = mask_contacts(text)
    assert count == 3
    assert "13900001111" not in masked
    assert "member.demo@example.com" not in masked
    assert "demo_member_01" not in masked
    assert masked.count(CONTACT_PLACEHOLDER) == 3

    second_pass, second_count = mask_contacts(masked)
    assert second_pass == masked
    assert second_count == 0


def test_mask_landline_and_qq():
    masked, count = mask_contacts("座机 021-87654321，QQ：12345678")
    assert count == 2
    assert "021-87654321" not in masked
    assert "12345678" not in masked


def test_masked_draft_content_on_member_read(
    client, identity, kb, monkeypatch
):
    monkeypatch.setattr(get_settings(), "butler_kb_threshold", 0.9)
    session_id, _ = create_session(client, identity)
    response = send_message(client, identity, session_id, "访客怎么预约会议室呀？")
    assert response.status_code == 201, response.text
    draft_id = latest_draft_id()

    with SessionLocal() as db:
        edit_and_approve(
            db,
            draft_id,
            reviewer_id=uuid.uuid4(),
            content="请致电 13900001111 或邮件 member.demo@example.com 联系管家。",
        )
        db.commit()

    listing = client.get(
        f"/api/mini/butler/sessions/{session_id}/messages", headers=identity
    )
    draft_items = [
        item for item in listing.json()["items"] if item["source_type"] == "ai_draft"
    ]
    assert len(draft_items) == 1
    content = draft_items[0]["content"]
    assert CONTACT_PLACEHOLDER in content
    assert "13900001111" not in content
    assert "member.demo@example.com" not in content
