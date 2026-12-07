"""Review domain functions used by the staff workbench.

The member API never calls these functions. A staff member approves, edits or
rejects a pending AI draft; only an approved draft becomes visible to the
member, and approving emits a durable butler.reply_ready event in the same
transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import events
from app.domain.review_state import StateConflict, transition_status
from app.models import ButlerEvent, ButlerMessage


class DraftNotFoundError(LookupError):
    """Raised when the draft id does not identify a draft in the given org."""


class ReviewConflictError(RuntimeError):
    """Raised when a review action is not valid for the current state."""


def _transition(current: str, action: str) -> str:
    try:
        return transition_status(current, action)
    except StateConflict as exc:
        raise ReviewConflictError(str(exc)) from exc


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock_draft(
    db: Session, draft_id: uuid.UUID, *, org_id: uuid.UUID | None = None
) -> ButlerMessage:
    stmt = select(ButlerMessage).where(ButlerMessage.id == draft_id).with_for_update()
    if org_id is not None:
        stmt = stmt.where(ButlerMessage.org_id == org_id)
    message = db.scalar(stmt)
    if (
        message is None
        or message.deleted_at is not None
        or message.source_type != "ai_draft"
        or message.review_status is None
    ):
        raise DraftNotFoundError(f"ai draft {draft_id} not found")
    return message


def _emit_reply_ready(
    db: Session,
    message: ButlerMessage,
    *,
    reviewer_id: uuid.UUID,
    review_mode: str,
) -> None:
    payload: dict[str, Any] = {
        "session_id": str(message.session_id),
        "message_id": str(message.id),
        "member_id": str(message.member_id),
        "reviewer_id": str(reviewer_id),
        "review_mode": review_mode,
        "preview": message.content[:80],
    }
    event_row = ButlerEvent(
        org_id=message.org_id,
        site_id=message.site_id,
        event_type="butler.reply_ready",
        aggregate_type="butler_message",
        aggregate_id=message.id,
        payload=payload,
    )
    db.add(event_row)
    db.flush()

    envelope = events.envelope(
        event_type="butler.reply_ready",
        org_id=message.org_id,
        site_id=message.site_id,
        aggregate_type="butler_message",
        aggregate_id=message.id,
        payload=payload,
    )
    envelope["event_id"] = str(event_row.id)
    events.queue_for_publish(db, envelope)


def approve_draft(
    db: Session,
    draft_id: uuid.UUID,
    *,
    reviewer_id: uuid.UUID,
    org_id: uuid.UUID | None = None,
) -> ButlerMessage:
    """Approve the draft as-is. Idempotent for an already approved draft."""

    message = _lock_draft(db, draft_id, org_id=org_id)
    if message.review_status == "approved":
        return message
    _transition(message.review_status, "approve")

    message.visible_to_member = True
    message.review_status = "approved"
    message.reviewed_by = reviewer_id
    message.reviewed_at = _now()
    message.read_at = None
    meta = dict(message.ai_draft or {})
    meta["approved_by"] = str(reviewer_id)
    meta["approved_at"] = message.reviewed_at.isoformat()
    message.ai_draft = meta

    _emit_reply_ready(db, message, reviewer_id=reviewer_id, review_mode="approve")
    db.flush()
    return message


def edit_and_approve(
    db: Session,
    draft_id: uuid.UUID,
    *,
    reviewer_id: uuid.UUID,
    content: str,
    org_id: uuid.UUID | None = None,
) -> ButlerMessage:
    """Replace the draft text, then approve it.

    The original AI text is retained under ai_draft.original_content for audit.
    """

    if not content or not content.strip():
        raise ValueError("content must not be blank")
    if len(content) > 2000:
        raise ValueError("content must be at most 2000 characters")

    message = _lock_draft(db, draft_id, org_id=org_id)
    if message.review_status == "approved":
        raise ReviewConflictError(f"draft {draft_id} was already approved")
    _transition(message.review_status, "edit")

    ai_meta = dict(message.ai_draft or {})
    ai_meta.setdefault("original_content", message.content)
    ai_meta["edited_by"] = str(reviewer_id)
    ai_meta["edited_at"] = _now().isoformat()
    message.ai_draft = ai_meta

    message.content = content
    message.visible_to_member = True
    message.review_status = "approved"
    message.reviewed_by = reviewer_id
    message.reviewed_at = _now()
    message.read_at = None
    message.meta = {**dict(message.meta or {}), "edited": True}

    _emit_reply_ready(db, message, reviewer_id=reviewer_id, review_mode="edit_and_approve")
    db.flush()
    return message


def reject_draft(
    db: Session,
    draft_id: uuid.UUID,
    *,
    reviewer_id: uuid.UUID,
    reason: str | None = None,
    org_id: uuid.UUID | None = None,
) -> ButlerMessage:
    """Reject the draft. It never becomes visible and emits no reply event."""

    if reason is not None and len(reason) > 500:
        raise ValueError("reason must be at most 500 characters")

    message = _lock_draft(db, draft_id, org_id=org_id)
    if message.review_status == "approved":
        raise ReviewConflictError(f"draft {draft_id} was already approved")
    if message.review_status == "rejected":
        return message
    _transition(message.review_status, "reject")

    message.visible_to_member = False
    message.review_status = "rejected"
    message.reviewed_by = reviewer_id
    message.reviewed_at = _now()
    message.review_note = reason
    message.meta = {
        **dict(message.meta or {}),
        "reject_reason": reason or "",
        "rejected_by": str(reviewer_id),
    }
    db.flush()
    return message


def list_pending_drafts(
    db: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[ButlerMessage]:
    """Review-queue helper for the workbench adapter."""

    stmt = (
        select(ButlerMessage)
        .where(
            ButlerMessage.org_id == org_id,
            ButlerMessage.source_type == "ai_draft",
            ButlerMessage.review_status == "pending",
            ButlerMessage.deleted_at.is_(None),
        )
        .order_by(ButlerMessage.created_at.asc())
        .limit(max(1, min(limit, 200)))
    )
    if site_id is not None:
        stmt = stmt.where(ButlerMessage.site_id == site_id)
    return list(db.scalars(stmt).all())
