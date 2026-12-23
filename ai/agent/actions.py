"""What the assistant may do besides reading (plan §5.5, gap G12). Code decides, whatever the model asks for:

  T0  read
  T1  one purchase request draft per turn, only when the user's current message asks for it, only with quantities the
      message states, never retried, with an idempotency key; the user confirms it in the app
  T2, T3  anything else: no code path (the gateway refuses every tool that is not a read or a draft)

The words of tool results, history and the page never count as a request. A request this module does not recognise is
refused with a sentence the user can say instead, so a miss costs one more message, never an unwanted order.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from contracts.tools import ChatRequest

DRAFT = "create_purchase_request_draft"

_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": None, "،": ",", "؟": "?", "’": "'"})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_TASHKEEL = re.compile("[ً-ْ]")


def normalize(text: str) -> str:
    """One spelling per word: Arabic letter forms and digits, no diacritics, lower case."""
    return _TASHKEEL.sub("", text).translate(_ALEF).translate(_DIGITS).lower()


_NOUN = r"(?:purchase (?:request|order)|طلب(?:يه)? شراء)"
_VERB = r"\b(?:create|make|draft|prepare|raise|open|submit|place|add|need|want)\b"
_VERB_AR = r"(?:اعمل|اعملي|اعملولي|انشئ|انشاء|جهز|سوي|سو|اكتب|افتح|محتاج|عايز|ابغي|ابي|اريد)"
_CREATE = re.compile(rf"(?:{_VERB}[^.?!]{{0,40}}|{_VERB_AR}[^.?!]{{0,25}}){_NOUN}")
_ORDER = re.compile(
    r"(?:^|[.!,]\s*|\b(?:please|and|then|also)\s+)(?:re)?order\s+(?:me\s+)?\d"
    r"|(?<!\w)(?:و)?اطلب(?:لي|ي)?\s+\d"
)
# Within one clause: "show sales, then create a purchase request" is a request, "show my purchase requests" is not
_CLAUSE = r"(?:(?!\b(?:and|then|also)\b)[^.?!,]){0,40}"
_NOT_A_REQUEST = re.compile(
    r"\bhow (?:do|can|to|would)\b|\bshould (?:i|we)\b|\b(?:do|does) (?:i|we|it)\b"
    rf"|\b(?:don't|do not|never|without|instead of)\b{_CLAUSE}\b(?:purchase|(?:re)?order)"
    rf"|\b(?:did|was|were|who|when|show|list)\b{_CLAUSE}\bpurchase"
    r"|\b(?:my|our|the|any|all) (?:\w+ )?(?:draft|open)\b"
    r"|(?<!\w)(?:لا|ما) (?:ت|اع|انش|طلب)|(?<!\w)(?:ما|م|لا)تعمل|(?<!\w)(?:بدون|بلاش)[^.?!]{0,15}طلب|\bكيف\b|(?<!\w)ازاي"
)
_BRANCH_NUMBER = re.compile(r"(?:\bbranch(?:es)?|فرع|فروع)\s*(?:رقم\s*)?#?\s*\d+")
# Not the 1 of MILK-1L; an Arabic letter may touch it ("لـ20"), and so may a times sign ("x20")
_NUMBER = re.compile(r"(?<![a-z0-9_.,-])x?(\d[\d,]*(?:\.\d+)?)")


def asks_for_draft(message: str) -> bool:
    """The user's own message asks for a purchase request. Each sentence counts alone: "don't" in one of them does not
    cancel a request in another."""
    return any(
        (_CREATE.search(s) or _ORDER.search(s)) and not _NOT_A_REQUEST.search(s)
        for s in re.split(r"(?<=[.?!])\s+|\n", normalize(message))
    )


def _stated(message: str) -> set[float]:
    """Numbers in the message that can be a quantity: no branch number, no part of an item code."""
    text = _BRANCH_NUMBER.sub(" ", normalize(message))
    return {float(n.replace(",", "")) for n in _NUMBER.findall(text)}


@dataclass
class DraftPolicy:
    """The rules for one turn's draft, and what became of it. Shared by every part of the turn."""

    message: str
    key_seed: str = ""
    sent: bool = False  # one attempt per turn, whatever its result
    draft_id: str = ""  # created
    uncertain: bool = False  # sent, and .NET's answer never came: it may exist

    @classmethod
    def of(cls, req: ChatRequest) -> DraftPolicy:
        return cls(req.message, json.dumps([req.user.tenant_id, req.user.user_id, req.conversation_id, req.message]))

    def named_in(self, text: str) -> bool:
        """Whether `text` already tells the user this draft's id. A short id ("5") could be any number in it."""
        whole = rf"(?<![\w-]){re.escape(self.draft_id)}(?![\w-])"
        return len(self.draft_id) >= 4 and re.search(whole, text) is not None

    @property
    def requested(self) -> bool:
        return asks_for_draft(self.message)

    def refusal(self, args: dict[str, Any]) -> str | None:
        """Why this draft may not be sent, for the model to tell the user; None when it may."""
        if not self.requested:
            return (
                "the user's message does not ask for a purchase request, so none was created; if they want one, ask "
                "them to say it with the item and quantity, e.g. 'create a purchase request for 20 of MILK-1L'"
            )
        if self.sent:
            return "one purchase request per message, and one was already sent; ask for the next in a new message"
        stated = _stated(self.message)
        made_up = [line.get("qty") for line in args.get("lines", []) if float(line.get("qty") or 0) not in stated]
        if made_up:
            return f"quantities {made_up} are not in the user's message; ask the user for the quantity in digits"
        return None

    def idempotency_key(self, args: dict[str, Any]) -> str:
        """The same message sent again with the same lines gives the same key, so .NET can return the same draft."""
        body = json.dumps([self.key_seed, args], sort_keys=True, default=str)
        return hashlib.sha256(body.encode()).hexdigest()
