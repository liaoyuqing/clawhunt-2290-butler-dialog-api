"""Unread count policy on plain message records."""

from __future__ import annotations

from app.domain.review_state import count_unread, is_unread_reply


def test_unread_counts_only_visible_unread_butler_replies():
    messages = [
        {"role": "butler", "visible_to_member": True, "read_at": None},
        {"role": "butler", "visible_to_member": True, "read_at": None},
        {"role": "butler", "visible_to_member": True, "read_at": "2026-12-07T00:00:00Z"},
        {"role": "butler", "visible_to_member": False, "read_at": None},
        {"role": "member", "visible_to_member": True, "read_at": None},
        {"role": "system", "visible_to_member": True, "read_at": None},
    ]
    assert count_unread(messages) == 2
    assert is_unread_reply(messages[0]) is True
    assert is_unread_reply(messages[2]) is False


def test_unread_empty_and_attribute_records():
    assert count_unread([]) == 0

    class Row:
        role = "butler"
        visible_to_member = True
        read_at = None

    assert count_unread([Row()]) == 1
