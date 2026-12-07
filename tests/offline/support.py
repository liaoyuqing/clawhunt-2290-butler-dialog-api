"""In-memory doubles for the offline unit suite."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.review_state import transition_status


class _FakePipeline:
    def __init__(self, redis: "FakeRedis") -> None:
        self._redis = redis
        self._last_key: str | None = None
        self._count = 0

    def incr(self, key: str) -> "_FakePipeline":
        self._last_key = key
        self._count = int(self._redis.store.get(key, 0)) + 1
        self._redis.store[key] = self._count
        return self

    def expire(self, key: str, seconds: int) -> "_FakePipeline":
        self._redis.expires[key] = seconds
        return self

    def execute(self) -> list[int]:
        return [self._count]


class FakeRedis:
    """Minimal INCR/EXPIRE surface used by RateLimiter."""

    def __init__(self) -> None:
        self.store: dict[str, int] = {}
        self.expires: dict[str, int] = {}

    def pipeline(self) -> _FakePipeline:
        return _FakePipeline(self)


@dataclass
class FakeDraft:
    id: str
    content: str
    status: str = "pending"
    visible_to_member: bool = False
    original_content: str | None = None
    review_note: str | None = None
    history: list[str] = field(default_factory=list)


class FakeDraftRepository:
    """Fake repository that applies the production transition policy."""

    def __init__(self, drafts: list[FakeDraft] | None = None) -> None:
        self._drafts = {draft.id: draft for draft in (drafts or [])}

    def get(self, draft_id: str) -> FakeDraft:
        return self._drafts[draft_id]

    def approve(self, draft_id: str) -> FakeDraft:
        draft = self._drafts[draft_id]
        if draft.status == "approved":
            return draft
        draft.status = transition_status(draft.status, "approve")
        draft.visible_to_member = True
        draft.history.append("approve")
        return draft

    def edit_and_approve(self, draft_id: str, content: str) -> FakeDraft:
        draft = self._drafts[draft_id]
        draft.status = transition_status(draft.status, "edit")
        draft.original_content = draft.content
        draft.content = content
        draft.visible_to_member = True
        draft.history.append("edit_and_approve")
        return draft

    def reject(self, draft_id: str, reason: str | None = None) -> FakeDraft:
        draft = self._drafts[draft_id]
        if draft.status == "rejected":
            return draft
        draft.status = transition_status(draft.status, "reject")
        draft.visible_to_member = False
        draft.review_note = reason
        draft.history.append("reject")
        return draft

    def pending(self) -> list[FakeDraft]:
        return [draft for draft in self._drafts.values() if draft.status == "pending"]
