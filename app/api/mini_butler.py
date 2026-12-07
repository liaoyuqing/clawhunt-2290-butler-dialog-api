"""Member-facing butler conversation endpoints.

Routes are mounted under /api/mini/butler by app.main. Member identity is read
from headers for this work order; the member-auth work order replaces
get_identity with the real WeChat session lookup (see README).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.domain.routing import route_confidence
from app.keywords import detect_money_keyword
from app.models import ButlerMembership, ButlerMessage, ButlerSession, utcnow
from app.rate_limit import RateLimiter, get_rate_limiter
from app.schemas import (
    CitationOut,
    HandoffOut,
    MessageCreate,
    MessageListOut,
    MessageOut,
    SessionCreate,
    SessionCreateOut,
    SessionOut,
    SendMessageOut,
    UnreadOut,
)
from app.security import mask_contacts
from app.services.butler_service import ButlerService, get_butler_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mini/butler", tags=["mini-butler"])

SYSTEM_REVIEW_PROMPT = "问题已转交管家团队，审核后回复你"
SYSTEM_HANDOFF_PROMPT = "该问题涉及费用、价格、金额或合同信息，AI 不提供金额计算。已转人工管家处理。"
SYSTEM_UNCERTAIN_PROMPT = "暂时没有匹配到已审核的知识，已为你转接人工管家。"


class MemberIdentity(BaseModel):
    member_id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID


def _parse_uuid(value: str | None, header_name: str) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise HTTPException(status_code=403, detail=f"invalid {header_name} header") from exc


def get_identity(
    db: Session = Depends(get_db),
    x_member_id: Annotated[str | None, Header(alias="X-Member-Id")] = None,
    x_org_id: Annotated[str | None, Header(alias="X-Org-Id")] = None,
    x_site_id: Annotated[str | None, Header(alias="X-Site-Id")] = None,
) -> MemberIdentity:
    """Identity boundary for the member mini program.

    The gateway, never the public internet, injects the three headers. This
    dependency validates their shape and then checks the active membership
    projection so a caller cannot impersonate another org/site by editing a
    header. The member-auth work order owns the factory that syncs memberships;
    this repository ships a small read-model table plus a seed helper.
    """

    member_id = _parse_uuid(x_member_id, "X-Member-Id")
    if member_id is None:
        raise HTTPException(status_code=401, detail="missing X-Member-Id header")
    settings = get_settings()
    org_id = _parse_uuid(x_org_id, "X-Org-Id") or uuid.UUID(settings.default_org_id)
    site_id = _parse_uuid(x_site_id, "X-Site-Id") or uuid.UUID(settings.default_site_id)
    membership = db.scalar(
        select(ButlerMembership.id).where(
            ButlerMembership.org_id == org_id,
            ButlerMembership.site_id == site_id,
            ButlerMembership.member_id == member_id,
            ButlerMembership.status == "active",
            ButlerMembership.deleted_at.is_(None),
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=403,
            detail="member is not active in this org/site",
        )
    return MemberIdentity(member_id=member_id, org_id=org_id, site_id=site_id)


DbSession = Annotated[Session, Depends(get_db)]
Identity = Annotated[MemberIdentity, Depends(get_identity)]
Butler = Annotated[ButlerService, Depends(get_butler_service)]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]


def _owned_session(
    db: Session,
    identity: MemberIdentity,
    session_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> ButlerSession:
    stmt = select(ButlerSession).where(
        ButlerSession.id == session_id,
        ButlerSession.member_id == identity.member_id,
        ButlerSession.org_id == identity.org_id,
        ButlerSession.site_id == identity.site_id,
        ButlerSession.status == "active",
        ButlerSession.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    session = db.scalar(stmt)
    if session is None:
        raise HTTPException(status_code=404, detail="butler session not found")
    return session


def _active_session(db: Session, identity: MemberIdentity) -> ButlerSession | None:
    return db.scalar(
        select(ButlerSession)
        .where(
            ButlerSession.member_id == identity.member_id,
            ButlerSession.org_id == identity.org_id,
            ButlerSession.site_id == identity.site_id,
            ButlerSession.status == "active",
            ButlerSession.deleted_at.is_(None),
        )
        .order_by(ButlerSession.created_at.desc())
        .limit(1)
    )


def _add_message(
    db: Session,
    session: ButlerSession,
    *,
    role: str,
    source_type: str,
    content: str,
    visible_to_member: bool,
    created_by: uuid.UUID | None = None,
    citations: list[dict] | None = None,
    review_status: str | None = None,
    ai_draft: dict | None = None,
    meta: dict | None = None,
) -> ButlerMessage:
    message = ButlerMessage(
        org_id=session.org_id,
        site_id=session.site_id,
        session_id=session.id,
        member_id=session.member_id,
        role=role,
        source_type=source_type,
        content=content,
        visible_to_member=visible_to_member,
        citations=citations or [],
        review_status=review_status,
        ai_draft=ai_draft,
        meta=meta or {},
        created_by=created_by,
    )
    db.add(message)
    return message


def _message_out(message: ButlerMessage) -> MessageOut:
    masked, replacements = mask_contacts(message.content)
    if replacements:
        logger.info("masked %s contact fragment(s) in message %s", replacements, message.id)
    citations = [CitationOut(**citation) for citation in (message.citations or [])]
    return MessageOut(
        id=message.id,
        session_id=message.session_id,
        role=message.role,  # type: ignore[arg-type]
        source_type=message.source_type,  # type: ignore[arg-type]
        content=masked,
        citations=citations,
        visible_to_member=message.visible_to_member,
        created_at=message.created_at,
    )


@router.post("/sessions", response_model=SessionCreateOut, status_code=201)
def create_or_reuse_session(
    payload: SessionCreate,
    response: Response,
    identity: Identity,
    db: DbSession,
) -> SessionCreateOut:
    existing = db.scalar(
        select(ButlerSession)
        .where(
            ButlerSession.member_id == identity.member_id,
            ButlerSession.org_id == identity.org_id,
            ButlerSession.site_id == identity.site_id,
            ButlerSession.status == "active",
            ButlerSession.deleted_at.is_(None),
        )
        .order_by(ButlerSession.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if existing is not None:
        existing.entry_page = payload.entry_page
        existing.entry_context = payload.entry_context
        existing.updated_at = utcnow()
        db.commit()
        response.status_code = 200
        return SessionCreateOut(session=SessionOut.model_validate(existing), reused=True)

    session = ButlerSession(
        org_id=identity.org_id,
        site_id=identity.site_id,
        member_id=identity.member_id,
        status="active",
        entry_page=payload.entry_page,
        entry_context=payload.entry_context,
        created_by=identity.member_id,
    )
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        # Concurrent create won the partial unique index; reuse that session.
        db.rollback()
        existing = _active_session(db, identity)
        if existing is None:  # pragma: no cover - defensive
            raise
        existing.entry_page = payload.entry_page
        existing.entry_context = payload.entry_context
        existing.updated_at = utcnow()
        db.commit()
        response.status_code = 200
        return SessionCreateOut(session=SessionOut.model_validate(existing), reused=True)

    return SessionCreateOut(session=SessionOut.model_validate(session), reused=False)


@router.post("/sessions/{session_id}/messages", response_model=SendMessageOut, status_code=201)
def send_message(
    session_id: uuid.UUID,
    payload: MessageCreate,
    response: Response,
    identity: Identity,
    db: DbSession,
    limiter: Limiter,
    butler: Butler,
) -> SendMessageOut:
    session = _owned_session(db, identity, session_id)

    limit_result = limiter.check(identity.member_id)
    response.headers["X-RateLimit-Limit"] = str(limit_result.limit)
    response.headers["X-RateLimit-Remaining"] = str(limit_result.remaining)
    if not limit_result.allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"rate limit exceeded: at most {limit_result.limit} messages "
                "per member per minute"
            ),
            headers={"Retry-After": str(limit_result.retry_after)},
        )

    settings = get_settings()
    threshold = settings.butler_kb_threshold

    member_message = _add_message(
        db,
        session,
        role="member",
        source_type="member_text",
        content=payload.content,
        visible_to_member=True,
        created_by=identity.member_id,
    )

    money_keyword = detect_money_keyword(payload.content)
    if money_keyword is not None:
        handoff_message = _add_message(
            db,
            session,
            role="system",
            source_type="system_prompt",
            content=SYSTEM_HANDOFF_PROMPT,
            visible_to_member=True,
            meta={
                "handoff": True,
                "matched_keyword": money_keyword,
                "options": [{"type": "handoff", "label": "转人工"}],
            },
        )
        db.commit()
        return SendMessageOut(
            session_id=session.id,
            status="handoff_required",
            messages=[_message_out(member_message), _message_out(handoff_message)],
            handoff=HandoffOut(required=True),
        )

    hits = butler.search_knowledge(
        db,
        org_id=session.org_id,
        site_id=session.site_id,
        query=payload.content,
        limit=5,
    )
    top_hit = hits[0] if hits else None
    top_score = top_hit.score if top_hit is not None else 0.0
    decision = route_confidence(top_score, threshold=threshold)

    if decision == "kb_answer" and top_hit is not None:
        answer = _add_message(
            db,
            session,
            role="butler",
            source_type="kb_answer",
            content=top_hit.content,
            visible_to_member=True,
            citations=[
                {
                    "knowledge_id": str(top_hit.knowledge_id),
                    "title": top_hit.title,
                    "category": top_hit.category,
                    "score": top_hit.score,
                }
            ],
            meta={
                "confidence": top_hit.score,
                "threshold": threshold,
                "matched_by": top_hit.matched_by,
                "matched_question": top_hit.question,
            },
        )
        db.commit()
        return SendMessageOut(
            session_id=session.id,
            status="kb_answered",
            messages=[_message_out(member_message), _message_out(answer)],
        )

    if decision == "handoff":
        handoff_message = _add_message(
            db,
            session,
            role="system",
            source_type="system_prompt",
            content=SYSTEM_UNCERTAIN_PROMPT,
            visible_to_member=True,
            meta={
                "handoff": True,
                "handoff_reason": "low_confidence",
                "top_kb_score": top_score,
                "options": [{"type": "handoff", "label": "转人工"}],
            },
        )
        db.commit()
        return SendMessageOut(
            session_id=session.id,
            status="handoff_required",
            messages=[_message_out(member_message), _message_out(handoff_message)],
            handoff=HandoffOut(required=True),
        )

    try:
        draft = butler.generate_draft(
            db,
            org_id=session.org_id,
            site_id=session.site_id,
            session_id=session.id,
            query=payload.content,
            context={"entry_page": session.entry_page, "entry_context": session.entry_context},
        )
    except Exception as exc:  # generation failure must not store half a turn
        db.rollback()
        logger.exception("butler draft generation failed for session %s", session_id)
        raise HTTPException(
            status_code=502,
            detail="butler draft generation failed, please retry",
        ) from exc

    draft_message = _add_message(
        db,
        session,
        role="butler",
        source_type="ai_draft",
        content=draft.content,
        visible_to_member=False,
        review_status="pending",
        ai_draft={
            "provider": draft.provider,
            "model": draft.model,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "latency_ms": draft.latency_ms,
            "confidence": draft.confidence,
            "kb_threshold": threshold,
            "top_kb_score": top_score,
        },
        meta={"review_queue": "butler", "top_kb_score": top_score},
    )
    system_message = _add_message(
        db,
        session,
        role="system",
        source_type="system_prompt",
        content=SYSTEM_REVIEW_PROMPT,
        visible_to_member=True,
        meta={"review_status": "pending"},
    )
    db.commit()
    return SendMessageOut(
        session_id=session.id,
        status="pending_review",
        messages=[_message_out(member_message), _message_out(system_message)],
    )


def _parse_cursor(raw: str) -> int:
    candidate = raw.strip()
    if not candidate:
        raise HTTPException(status_code=422, detail="invalid after cursor")
    try:
        cursor = int(candidate)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="invalid after cursor") from exc
    if cursor < 0:
        raise HTTPException(status_code=422, detail="invalid after cursor")
    return cursor


@router.get("/sessions/{session_id}/messages", response_model=MessageListOut)
def list_messages(
    session_id: uuid.UUID,
    identity: Identity,
    db: DbSession,
    after: Annotated[str | None, Query(max_length=160)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> MessageListOut:
    session = _owned_session(db, identity, session_id)

    stmt = select(ButlerMessage).where(
        ButlerMessage.session_id == session.id,
        ButlerMessage.visible_to_member.is_(True),
        ButlerMessage.deleted_at.is_(None),
    )
    if after is not None:
        stmt = stmt.where(ButlerMessage.seq > _parse_cursor(after))
    stmt = stmt.order_by(ButlerMessage.seq.asc()).limit(limit + 1)
    rows = list(db.scalars(stmt).all())
    has_more = len(rows) > limit
    items = rows[:limit]

    read_at = utcnow()
    unread_items = [
        item for item in items if item.role == "butler" and item.read_at is None
    ]
    if unread_items:
        for item in unread_items:
            item.read_at = read_at
        db.commit()

    next_cursor: str | None = None
    if items:
        next_cursor = str(items[-1].seq)
    elif after is not None:
        next_cursor = after

    return MessageListOut(
        items=[_message_out(item) for item in items],
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.get("/unread", response_model=UnreadOut)
def unread_count(identity: Identity, db: DbSession) -> UnreadOut:
    total = db.scalar(
        select(func.count(ButlerMessage.id))
        .join(ButlerSession, ButlerSession.id == ButlerMessage.session_id)
        .where(
            ButlerMessage.org_id == identity.org_id,
            ButlerMessage.site_id == identity.site_id,
            ButlerMessage.member_id == identity.member_id,
            ButlerMessage.role == "butler",
            ButlerMessage.visible_to_member.is_(True),
            ButlerMessage.read_at.is_(None),
            ButlerMessage.deleted_at.is_(None),
            ButlerSession.deleted_at.is_(None),
        )
    )
    return UnreadOut(unread=int(total or 0))
