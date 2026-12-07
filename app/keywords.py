"""Intent keywords that must never go through AI generation.

The AI butler does not calculate money. Questions that mention fees, prices or
contracts are handed to a human immediately instead of being answered or
drafted.
"""

MONEY_KEYWORDS: tuple[str, ...] = (
    "费用",
    "价格",
    "多少钱",
    "报价",
    "合同",
    "发票",
    "收费",
    "计费",
    "账单",
    "付款",
    "押金",
    "定金",
    "租金",
    "折扣",
    "优惠",
    "预算",
    "成本",
)


def detect_money_keyword(text: str) -> str | None:
    """Return the first matched keyword, or None."""

    for keyword in MONEY_KEYWORDS:
        if keyword in text:
            return keyword
    return None
