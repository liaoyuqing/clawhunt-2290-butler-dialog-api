"""Confidence bands and the configured threshold, without a database."""

from __future__ import annotations

from app.domain.routing import classify_score, route_confidence


def test_confidence_bands():
    assert classify_score(1.0) == "kb_answer"
    assert classify_score(0.9) == "kb_answer"
    assert classify_score(0.89) == "ai_draft"
    assert classify_score(0.6) == "ai_draft"
    assert classify_score(0.59) == "handoff"
    assert classify_score(0.0) == "handoff"
    assert classify_score(None) == "handoff"


def test_threshold_is_the_direct_answer_boundary():
    assert route_confidence(1.0, threshold=0.82) == "kb_answer"
    assert route_confidence(0.95, threshold=0.82) == "kb_answer"
    assert route_confidence(0.86, threshold=0.82) == "kb_answer"
    assert route_confidence(0.82, threshold=0.82) == "kb_answer"
    assert route_confidence(0.81, threshold=0.82) == "ai_draft"


def test_below_threshold_uses_draft_and_handoff_bands():
    assert route_confidence(0.6, threshold=0.82) == "ai_draft"
    assert route_confidence(0.59, threshold=0.82) == "handoff"
    assert route_confidence(0.65, threshold=0.7) == "ai_draft"
    assert route_confidence(0.49, threshold=0.5) == "handoff"


def test_high_threshold_still_routes_a_similarity_hit_to_review():
    assert route_confidence(0.86, threshold=0.9) == "ai_draft"
    assert route_confidence(1.0, threshold=1.01) == "ai_draft"
