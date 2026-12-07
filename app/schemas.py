"""Request and response schemas for the member-facing butler API."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SessionCreate(BaseModel):
    entry_page: str | None = Field(default=None, max_length=128)
    entry_context: dict[str, Any] = Field(default_factory=dict)

    @field_validator("entry_context")
    @classmethod
    def _limit_context_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 4096:
            raise ValueError("entry_context must be at most 4096 bytes when serialized")
        return value


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    member_id: uuid.UUID
    status: str
    entry_page: str | None
    entry_context: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class SessionCreateOut(BaseModel):
    session: SessionOut
    reused: bool


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=500)

    @field_validator("content")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be blank")
        return value


class CitationOut(BaseModel):
    knowledge_id: uuid.UUID
    title: str
    category: str
    score: float


class MessageOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    role: Literal["member", "butler", "system"]
    source_type: Literal["member_text", "kb_answer", "ai_draft", "system_prompt", "human_reply"]
    content: str
    citations: list[CitationOut] = Field(default_factory=list)
    visible_to_member: bool
    created_at: datetime


class HandoffOut(BaseModel):
    required: bool = True
    options: list[dict[str, str]] = Field(
        default_factory=lambda: [{"type": "handoff", "label": "转人工"}]
    )


class SendMessageOut(BaseModel):
    session_id: uuid.UUID
    status: Literal["kb_answered", "pending_review", "handoff_required"]
    messages: list[MessageOut]
    handoff: HandoffOut | None = None


class MessageListOut(BaseModel):
    items: list[MessageOut]
    next_cursor: str | None
    has_more: bool


class UnreadOut(BaseModel):
    unread: int
