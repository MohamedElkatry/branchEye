"""Tenant-written text in published results (C-059): plain text, never markup.

Product, category, supplier, item, branch-source and waste-reason names come from the customer's systems. They are
published as PLAIN TEXT: control, bidirectional-override and zero-width characters are removed, whitespace is collapsed,
markup delimiters are neutralised and the length is capped. The JSON encoding of the response is the output
encoding; the consumer (.NET, the UI, the assistant) must still render the field as text and never as HTML.
Identifiers (`branch_id`, `product_id`, `item_id`, `supplier_id`) are opaque keys and are NOT changed.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MAX_NAME = 80
_TAG = re.compile(r"<[^<>]{0,200}>")
_BIDI_AND_ZERO_WIDTH = dict.fromkeys(
    [*range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x2065), *range(0x2066, 0x206A), 0xFEFF, 0x00AD]
)


def clean_text(value: Any, limit: int = MAX_NAME) -> str | None:
    """`value` as safe plain text of at most `limit` characters; None for None, NaN or an empty result."""
    if value is None:
        return None
    text = str(value)
    if text.lower() in ("nan", "none", "<na>"):
        return None
    text = unicodedata.normalize("NFC", text).translate(_BIDI_AND_ZERO_WIDTH)
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in text)
    text = _TAG.sub(" ", text).replace("<", "\uff1c").replace(">", "\uff1e")  # tags removed, stray brackets full-width
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "\u2026"
    return text or None
