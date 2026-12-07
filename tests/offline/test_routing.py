"""Binary threshold routing, without a database."""

from __future__ import annotations

from app.domain.routing import route_confidence


def test_threshold_is_the_direct_answer_boundary():
    assert route_confidence(1.0, threshold=0.82) == "kb_answer"
    assert route_confidence(0.95, threshold=0.82) == "kb_answer"
    assert route_confidence(0.86, threshold=0.82) == "kb_answer"
    assert route_confidence(0.82, threshold=0.82) == "kb_answer"
    assert route_confidence(0.81, threshold=0.82) == "ai_draft"


def test_any_score_below_threshold_is_a_draft():
    assert route_confidence(0.6, threshold=0.82) == "ai_draft"
    assert route_confidence(0.59, threshold=0.82) == "ai_draft"
    assert route_confidence(0.3, threshold=0.82) == "ai_draft"
    assert route_confidence(0.0, threshold=0.82) == "ai_draft"
    assert route_confidence(None, threshold=0.82) == "ai_draft"
    assert route_confidence(0.49, threshold=0.5) == "ai_draft"


def test_high_threshold_still_routes_a_similarity_hit_to_review():
    assert route_confidence(0.86, threshold=0.9) == "ai_draft"
    assert route_confidence(1.0, threshold=1.01) == "ai_draft"


def test_draft_band_is_not_a_handoff_band():
    # There are exactly two routing outcomes; money keywords are handled before
    # routing and are intentionally not part of this policy function.
    outcomes = {
        route_confidence(score, threshold=0.82)
        for score in (1.0, 0.82, 0.8199, 0.6, 0.3, 0.0, None)
    }
    assert outcomes == {"kb_answer", "ai_draft"}
