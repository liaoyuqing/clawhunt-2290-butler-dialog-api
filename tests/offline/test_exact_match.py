"""Normalized exact matching is the only direct-answer path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.butler_service import match_knowledge, normalize_question

ROOT = Path(__file__).resolve().parents[2]
DATASET = json.loads((ROOT / "data" / "knowledge_qa_30.json").read_text(encoding="utf-8"))


def test_normalize_question_ignores_width_case_space_and_punctuation():
    expected = normalize_question("访客如何预约会议室？")
    assert normalize_question("  访客 如何预约会议室?  ") == expected
    assert normalize_question("访客如何预约会议室") == expected
    assert normalize_question("ＡＢＣ") == "abc"


@pytest.mark.parametrize("item", DATASET["items"], ids=[item["question"] for item in DATASET["items"]])
def test_every_dataset_question_is_an_exact_match(item):
    score, matched_by = match_knowledge(
        item["question"], item["question"], list(item["keywords"])
    )
    assert matched_by == "exact"
    assert score == 1.0


def test_exact_match_accepts_different_punctuation():
    item = DATASET["items"][0]
    score, matched_by = match_knowledge(
        "  " + item["question"].replace("？", "?") + " ",
        item["question"],
        list(item["keywords"]),
    )
    assert (score, matched_by) == (1.0, "exact")


def test_paraphrase_is_similarity_not_exact():
    item = DATASET["items"][0]
    score, matched_by = match_knowledge(
        "访客怎么预约会议室呀？", item["question"], list(item["keywords"])
    )
    assert matched_by == "similarity"
    assert 0.6 <= score < 0.9


def test_high_bigram_but_not_verbatim_keeps_real_similarity():
    item = DATASET["items"][0]
    score, matched_by = match_knowledge(
        "访客如何预约会议室的啊", item["question"], list(item["keywords"])
    )
    assert matched_by == "similarity"
    assert score >= 0.9
