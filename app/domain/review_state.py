"""Pure review state machine and unread predicates.

The database layer in app.domain.review owns locking and persistence; these
helpers keep the state transitions testable without PostgreSQL.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


class StateConflict(ValueError):
    """Raised when a review action is invalid for the current draft state."""


def transition_status(current: str, action: str) -> str:
    """Return the next review status for action.

    approve is idempotent for an already approved draft; reject is idempotent
    for an already rejected draft. All other invalid transitions raise
    StateConflict.
    """

    if action == "approve":
        if current == "approved":
            return "approved"
        if current != "pending":
            raise StateConflict(f"cannot approve a draft in state {current!r}")
        return "approved"

    if action == "edit":
        if current != "pending":
            raise StateConflict(f"cannot edit a draft in state {current!r}")
        return "approved"

    if action == "reject":
        if current == "approved":
            raise StateConflict("cannot reject an already approved draft")
        if current == "rejected":
            return "rejected"
        if current != "pending":
            raise StateConflict(f"cannot reject a draft in state {current!r}")
        return "rejected"

    raise ValueError(f"unknown review action {action!r}")


def _field(message: Any, name: str) -> Any:
    if isinstance(message, Mapping):
        return message.get(name)
    return getattr(message, name, None)


def is_unread_reply(message: Any) -> bool:
    """A butler reply is unread when visible and not yet marked read."""

    return (
        _field(message, "role") == "butler"
        and bool(_field(message, "visible_to_member"))
        and _field(message, "read_at") is None
    )


def count_unread(messages: Iterable[Any]) -> int:
    return sum(1 for message in messages if is_unread_reply(message))
