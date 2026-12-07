"""Draft state machine approve/edit/reject on a fake repository."""

from __future__ import annotations

import pytest

from app.domain.review_state import StateConflict
from tests.offline.support import FakeDraft, FakeDraftRepository


def make_repo() -> FakeDraftRepository:
    return FakeDraftRepository(
        [
            FakeDraft(id="d1", content="原始草稿"),
            FakeDraft(id="d2", content="第二条草稿"),
        ]
    )


def test_approve_makes_visible_and_is_idempotent():
    repo = make_repo()
    draft = repo.approve("d1")
    assert draft.status == "approved"
    assert draft.visible_to_member is True
    again = repo.approve("d1")
    assert again is draft
    assert len(draft.history) == 1
    assert [item.id for item in repo.pending()] == ["d2"]


def test_edit_replaces_content_and_keeps_original():
    repo = make_repo()
    draft = repo.edit_and_approve("d1", "人工改写后的回复")
    assert draft.status == "approved"
    assert draft.visible_to_member is True
    assert draft.content == "人工改写后的回复"
    assert draft.original_content == "原始草稿"


def test_reject_keeps_hidden_and_is_idempotent():
    repo = make_repo()
    draft = repo.reject("d1", reason="信息不足")
    assert draft.status == "rejected"
    assert draft.visible_to_member is False
    assert draft.review_note == "信息不足"
    repo.reject("d1")
    assert len(draft.history) == 1
    assert [item.id for item in repo.pending()] == ["d2"]


def test_invalid_transitions_raise():
    repo = make_repo()
    repo.approve("d1")
    with pytest.raises(StateConflict):
        repo.edit_and_approve("d1", "不能重复编辑")
    with pytest.raises(StateConflict):
        repo.reject("d1")

    repo.reject("d2")
    with pytest.raises(StateConflict):
        repo.approve("d2")
