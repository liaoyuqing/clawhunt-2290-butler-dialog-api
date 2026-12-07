"""Durable event outbox plus best-effort Redis fan-out.

The review domain functions append an event row in the same transaction that
makes the reply visible. After a successful commit the event is published on
Redis so the subscription-notification service can react. The outbox row is
the source of truth when Redis is temporarily unavailable.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import redis
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal

logger = logging.getLogger(__name__)

_publisher: redis.Redis | None = None


def _redis() -> redis.Redis:
    global _publisher
    if _publisher is None:
        _publisher = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    return _publisher


def envelope(
    *,
    event_type: str,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "org_id": str(org_id),
        "site_id": str(site_id),
        "aggregate_type": aggregate_type,
        "aggregate_id": str(aggregate_id),
        "payload": payload,
    }


def queue_for_publish(db: Session, message: dict[str, Any]) -> None:
    """Queue an envelope on the session; it is published after commit."""

    bucket = db.info.setdefault("butler_events", [])
    bucket.append(message)


def _publish_pending(session: Session) -> None:
    pending = session.info.pop("butler_events", [])
    if not pending:
        return
    channel = get_settings().butler_event_channel
    client = _redis()
    for message in pending:
        try:
            client.publish(channel, json.dumps(message, ensure_ascii=False, default=str))
        except redis.RedisError as exc:  # pragma: no cover - outage behaviour
            logger.warning("event publish failed; outbox row retained: %s", exc)


def _discard_pending(session: Session) -> None:
    session.info.pop("butler_events", None)


sa_event.listen(SessionLocal, "after_commit", _publish_pending)
sa_event.listen(SessionLocal, "after_rollback", _discard_pending)
