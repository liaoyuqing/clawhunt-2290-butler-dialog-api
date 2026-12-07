"""Outbound contact masking.

Every message content is scanned before it is returned to the member. Phone
numbers, e-mail addresses, WeChat IDs and QQ numbers are replaced by a fixed
placeholder so they cannot leak through a knowledge answer or an AI draft.
"""

from __future__ import annotations

import re

CONTACT_PLACEHOLDER = "[联系方式已隐藏]"

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_MOBILE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_LANDLINE = re.compile(r"(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)")
# Capture only the identifier after a label so ordinary words stay readable.
_WECHAT = re.compile(
    r"(?i)(?:微信|wechat|weixin|vx|v信)\s*(?:号|id)?\s*(?:是|为)?\s*[:：]?\s*([A-Za-z][\-_A-Za-z0-9]{5,19})"
)
_QQ = re.compile(r"(?i)(?:qq)\s*(?:号)?\s*(?:是|为)?\s*[:：]?\s*(\d{5,11})")

_PATTERNS: tuple[re.Pattern[str], ...] = (_EMAIL, _MOBILE, _LANDLINE, _WECHAT, _QQ)


def _replace(pattern: re.Pattern[str], text: str, counter: list[int]) -> str:
    def repl(match: re.Match[str]) -> str:
        counter[0] += 1
        if match.groups():
            whole = match.group(0)
            start, end = match.span(1)
            base_start = match.start(0)
            return whole[: start - base_start] + CONTACT_PLACEHOLDER + whole[end - base_start :]
        return CONTACT_PLACEHOLDER

    return pattern.sub(repl, text)


def mask_contacts(text: str) -> tuple[str, int]:
    """Return the masked text together with the number of replacements.

    The scan is deterministic and idempotent: the placeholder itself contains
    no contact-shaped token, so a second pass is a no-op.
    """

    if not text:
        return text, 0
    counter = [0]
    masked = text
    for pattern in _PATTERNS:
        masked = _replace(pattern, masked, counter)
    return masked, counter[0]
