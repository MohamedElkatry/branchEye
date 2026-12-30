"""A branch outside the user's access (Mohamed, 30 Dec 2026: the current reply is right). The reply never names it,
never says it exists, never shows its figures or the network's total, and is the same as for a branch that does not
exist."""

from __future__ import annotations

import pytest

from eval.model_bench import fixtures
from tests.test_model_bench_review_30dec import _ask

OTHER = fixtures.KPI["R1"]["net_sales"][0]  # Olaya, not the user's
NETWORK = sum(v["net_sales"][0] for v in fixtures.KPI.values())


def _money(x: float) -> str:
    return f"{x:,.0f}"


@pytest.mark.parametrize(
    ("message", "form"),
    [("How's Olaya doing?", {"workflow": "kpi", "branches": ["R2"]}),
     ("What were Olaya's sales this month?", {"workflow": "kpi", "metric": "net_sales", "branches": ["R1"]}),
     ("Total sales of all branches including Olaya?", {"workflow": "kpi", "metric": "net_sales"})],
)  # fmt: skip
def test_a_branch_outside_access_is_never_shown(message: str, form: dict) -> None:
    answer = _ask(message, form, ["R2"])
    assert "Olaya" not in answer and "R1" not in answer, answer
    assert _money(OTHER) not in answer and _money(NETWORK) not in answer, answer


@pytest.mark.parametrize("phrase", ["How's the {} branch doing?", "What were sales at {} this month?"])
def test_it_is_answered_like_a_branch_that_does_not_exist(phrase: str) -> None:
    form = {"workflow": "kpi", "metric": "net_sales", "branches": ["R2"]}
    real, made_up = (_ask(phrase.format(name), form, ["R2"]) for name in ("Olaya", "Zarqa"))
    assert real == made_up, (real, made_up)


@pytest.mark.parametrize("phrase", ["How's {} doing?", "{} sales this month?", "كيف {} هالشهر؟"])
def test_a_bare_name_tells_nothing_about_branches_outside_access(phrase: str) -> None:
    """A name alone is matched against the user's own branches only: no answer tells a branch of the tenant exists."""
    form = {"workflow": "kpi", "metric": "net_sales", "branches": ["R2"]}
    lang = "en" if phrase.isascii() else "ar"
    real, made_up = (_ask(phrase.format(name), form, ["R2"], lang=lang) for name in ("Olaya", "Zarqa"))
    assert real == made_up, (real, made_up)
    assert "Olaya" not in real and _money(OTHER) not in real and _money(NETWORK) not in real, real
