"""Deterministic confidence routing shared by the API and offline tests.

A knowledge hit at or above the configured threshold is answered verbatim from
the matched record. Any hit below the threshold goes to the AI draft/review
queue; money keywords are short-circuited before routing and never reach the
generator. There is no third "low confidence handoff" band.
"""

from __future__ import annotations

def route_confidence(score: float | None, *, threshold: float = 0.82) -> str:
    """Return kb_answer or ai_draft for the best knowledge hit.

    The threshold is the direct-answer boundary, not only an exact-match gate.
    A similarity hit at or above the threshold still returns the matched
    knowledge answer verbatim; it never invokes generation or rewrites the
    content. Anything below the threshold is a miss from the member's point of
    view and is drafted for L1 review.
    """

    value = float(score or 0.0)
    if value >= threshold:
        return "kb_answer"
    return "ai_draft"
