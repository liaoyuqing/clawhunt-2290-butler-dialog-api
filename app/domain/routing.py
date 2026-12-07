"""Deterministic confidence routing shared by the API and offline tests.

A knowledge hit at or above the configured threshold may be answered verbatim
from the matched record. Similarity is a confidence signal: once it clears the
threshold the matched answer is returned unchanged; below the threshold the
question is drafted or handed off.
"""

from __future__ import annotations

DIRECT_SCORE = 0.9
DRAFT_SCORE = 0.6


def classify_score(score: float | None) -> str:
    """Map a bare relevance score to a base confidence band."""

    value = float(score or 0.0)
    if value >= DIRECT_SCORE:
        return "kb_answer"
    if value >= DRAFT_SCORE:
        return "ai_draft"
    return "handoff"


def route_confidence(score: float | None, *, threshold: float = 0.82) -> str:
    """Return kb_answer, ai_draft or handoff for the best knowledge hit.

    The threshold is the direct-answer boundary, not only an exact-match gate.
    A similarity hit at or above the threshold still returns the matched
    knowledge answer verbatim; it never invokes generation or rewrites the
    content. Below the threshold the question follows the draft/handoff bands.
    """

    value = float(score or 0.0)
    if value >= threshold:
        return "kb_answer"
    if value >= DRAFT_SCORE:
        return "ai_draft"
    return "handoff"
