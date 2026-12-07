"""Money keywords short-circuit generation."""

from __future__ import annotations

import pytest

from app.keywords import MONEY_KEYWORDS, detect_money_keyword


@pytest.mark.parametrize("keyword", MONEY_KEYWORDS)
def test_each_money_keyword_is_detected(keyword):
    assert detect_money_keyword(f"请问{keyword}怎么算？") == keyword


def test_non_money_question_is_not_flagged():
    assert detect_money_keyword("访客如何预约会议室？") is None
    assert detect_money_keyword("园区里有健身房吗？") is None
