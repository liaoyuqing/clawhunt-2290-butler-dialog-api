"""Confidence bands and the exact-match gate, without a database."""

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


def test_exact_match_can_answer_only_above_threshold():
    assert route_confidence(1.0, threshold=0.82, exact_match=True) == "kb_answer"
    assert route_confidence(1.0, threshold=1.01, exact_match=True) == "ai_draft"


def test_similarity_never_produces_a_direct_answer():
    assert route_confidence(0.95, threshold=0.82, exact_match=False) == "ai_draft"
    assert route_confidence(0.89, threshold=0.5, exact_match=False) == "ai_draft"


def test_low_confidence_hands_off():
    assert route_confidence(0.59, threshold=0.82, exact_match=False) == "handoff"
    assert route_confidence(0.59, threshold=0.5, exact_match=False) == "handoff"
