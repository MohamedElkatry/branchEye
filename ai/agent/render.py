"""How code writes a number from the ledger (plan Phase 2): exact digits from the source, grouped thousands,
"%" or the currency. Western digits in Arabic answers too (tools return them that way)."""

from __future__ import annotations

from decimal import Decimal

from agent.evidence import Evidence

CURRENCY_AR = {
    "SAR": "ريال",
    "QAR": "ريال",
    "OMR": "ريال",
    "AED": "درهم",
    "EGP": "جنيه",
    "USD": "دولار",
    "KWD": "دينار",
    "BHD": "دينار",
    "JOD": "دينار",
}
LABEL_AR = {"DEMO DATA — NOT PRODUCTION VALIDATED": "بيانات تجريبية — غير معتمدة للإنتاج"}


def plain(value: float) -> str:
    """The exact value with grouped thousands: 182450.0 -> "182,450", 29.81 -> "29.81", -0.0 -> "0"."""
    text = f"{Decimal(repr(float(value) + 0.0)):,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def render(e: Evidence, lang: str, *, with_unit: bool = True, magnitude: bool = False) -> str:
    """`magnitude`: drop the sign, for a fall the sentence already words as one ("fell 5.2%")."""
    number = plain(abs(e.display) if magnitude else e.display)
    if not with_unit:
        return number
    if e.unit == "pct":
        return f"{number}%"
    if e.unit == "money" and e.currency:
        currency = CURRENCY_AR.get(e.currency, e.currency) if lang == "ar" else e.currency
        return f"{number} {currency}"
    return number
