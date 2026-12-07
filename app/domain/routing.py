"""Deterministic confidence routing shared by the API and offline tests.

The AI module may return a relevance score. This policy turns that score into
one of three actions. Exact knowledge questions are the only path that may be
answered verbatim from the knowledge base; similarity hits never bypass review.
"""

from __future__ import annotations

DIRECT_SCORE = 0.9
DRAFT_SCORE = 0.6


def classify_score(score: float | None) -> str:
    """Map a relevance score to the base confidence band."""

    value = float(score or 0.0)
    if value >= DIRECT_SCORE:
        return "kb_answer"
    if value >= DRAFT_SCORE:
        return "ai_draft"
    return "handoff"


def route_confidence(
    score: float | None,
    *,
    threshold: float = 0.82,
    exact_match: bool = False,
) -> str:
    """Return kb_answer, ai_draft or handoff for one candidate.

    Only an exact normalized question match can produce a direct answer, and it
    must still meet the configured threshold. A high bigram score is a
    similarity signal, not proof of a verbatim answer, so it is downgraded to a
    draft for human review.
    """

    value = float(score or 0.0)
    if exact_match:
        return "kb_answer" if value >= threshold else "ai_draft"
    decision = classify_score(value)
    if decision == "kb_answer":
        return "ai_draft"
    return decision
