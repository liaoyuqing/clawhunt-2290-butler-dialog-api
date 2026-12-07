"""Butler AI service interface and local stub.

The AI module owns retrieval and generation. This repository calls it through
the ButlerService protocol. The shipped stub is deterministic and offline:
retrieval scores published knowledge by character-bigram similarity, and draft
generation returns a fixed template. Replace StubButlerService with an HTTP
adapter (see README, "Integration points") without touching the API layer.
"""

from __future__ import annotations

import re
import time
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ButlerKnowledge


@dataclass(frozen=True)
class KnowledgeHit:
    knowledge_id: uuid.UUID
    title: str
    category: str
    content: str
    score: float
    question: str
    matched_by: str = "similarity"


@dataclass(frozen=True)
class DraftResult:
    content: str
    provider: str
    model: str
    confidence: float | None
    latency_ms: int


class ButlerService(Protocol):
    """Contract implemented by the AI module's butler service adapter."""

    def search_knowledge(
        self,
        db: Session,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        query: str,
        limit: int = 5,
    ) -> list[KnowledgeHit]: ...

    def generate_draft(
        self,
        db: Session,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        session_id: uuid.UUID,
        query: str,
        context: dict[str, Any] | None = None,
    ) -> DraftResult: ...


_NORMALIZE_RE = re.compile(r"[^\w]+", re.UNICODE)
SIMILARITY_CAP = 0.89


def normalize_question(text: str) -> str:
    """NFKC, case-fold and strip whitespace/punctuation for exact matching."""

    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    return _NORMALIZE_RE.sub("", normalized)


def _normalize(text: str) -> str:
    return normalize_question(text)


def _bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return set(text)
    return {text[index : index + 2] for index in range(len(text) - 1)}


def _dice(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return 2.0 * len(left & right) / (len(left) + len(right))


def score_question(query: str, question: str, keywords: list[str]) -> float:
    """Deterministic retrieval score used by the stub (0.0 - 1.0)."""

    query_norm = _normalize(query)
    question_norm = _normalize(question)
    if not query_norm or not question_norm:
        return 0.0
    if query_norm == question_norm:
        return 1.0

    score = _dice(_bigrams(query_norm), _bigrams(question_norm))

    shorter, longer = sorted((query_norm, question_norm), key=len)
    if len(shorter) >= 4 and shorter in longer and len(shorter) / len(longer) >= 0.6:
        score = max(score, 0.9)

    keyword_hits = 0
    for keyword in keywords:
        keyword_norm = _normalize(keyword)
        if len(keyword_norm) >= 2 and keyword_norm in query_norm:
            keyword_hits += 1
    if keyword_hits >= 2:
        score = max(score, 0.86)
    elif keyword_hits == 1 and len(_normalize(keywords[0])) >= 3:
        score = max(score, 0.83)

    return round(min(score, 1.0), 4)


def match_knowledge(
    query: str,
    question: str,
    keywords: list[str],
    *,
    similarity_cap: float = SIMILARITY_CAP,
) -> tuple[float, str]:
    """Return (score, matched_by) for one knowledge row.

    Only a normalized exact question match scores 1.0 with matched_by=exact.
    Similarity is capped below the direct-answer band so a high bigram score can
    never be mistaken for a verbatim knowledge answer.
    """

    query_norm = normalize_question(query)
    question_norm = normalize_question(question)
    if query_norm and query_norm == question_norm:
        return 1.0, "exact"
    raw = score_question(query, question, keywords)
    return round(min(raw, similarity_cap), 4), "similarity"


class StubButlerService:
    """Offline implementation used by tests and local development."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def search_knowledge(
        self,
        db: Session,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        query: str,
        limit: int = 5,
    ) -> list[KnowledgeHit]:
        self.calls.append({"method": "search_knowledge", "query": query})
        stmt = (
            select(ButlerKnowledge)
            .where(
                ButlerKnowledge.org_id == org_id,
                ButlerKnowledge.status == "published",
                ButlerKnowledge.deleted_at.is_(None),
                or_(
                    ButlerKnowledge.site_id == site_id,
                    ButlerKnowledge.site_id.is_(None),
                ),
            )
            .limit(500)
        )
        rows = db.scalars(stmt).all()
        hits: list[KnowledgeHit] = []
        for row in rows:
            score, matched_by = match_knowledge(
                query, row.question, list(row.keywords or [])
            )
            if score <= 0:
                continue
            hits.append(
                KnowledgeHit(
                    knowledge_id=row.id,
                    title=row.title,
                    category=row.category,
                    content=row.answer,
                    score=score,
                    question=row.question,
                    matched_by=matched_by,
                )
            )
        hits.sort(key=lambda hit: (hit.matched_by != "exact", -hit.score, hit.title))
        return hits[:limit]

    def generate_draft(
        self,
        db: Session,
        *,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        session_id: uuid.UUID,
        query: str,
        context: dict[str, Any] | None = None,
    ) -> DraftResult:
        self.calls.append({"method": "generate_draft", "query": query})
        started = time.perf_counter()
        snippet = query.strip()
        if len(snippet) > 30:
            snippet = snippet[:30] + "..."
        content = (
            f"您好，已收到您关于「{snippet}」的咨询。"
            "这个问题需要管家团队进一步核实，我们会在审核后尽快回复您，感谢耐心等待。"
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        settings = get_settings()
        return DraftResult(
            content=content,
            provider=settings.butler_service_provider,
            model=settings.butler_service_model,
            confidence=None,
            latency_ms=latency_ms,
        )


_stub_service = StubButlerService()


def get_butler_service() -> ButlerService:
    return _stub_service


def get_stub_service() -> StubButlerService:
    """Return the concrete stub (tests inspect its call log)."""

    return _stub_service
