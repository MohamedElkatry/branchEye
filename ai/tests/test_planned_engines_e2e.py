"""The five newly built engines in the real DAG: with their flags on, the whole run on the synthetic tenant (every
table, the real forecast) completes them, publishes each to its own kind with the C-055 envelope, and changes nothing
for the other engines. With the flags off (the default) they are skipped and nothing new is published."""

from __future__ import annotations

import pytest

from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from engines.registry import all_engines
from tests.synthetic_tenant import snapshot as full_snapshot

FLAGS = ("BE_PATTERNS", "BE_INVENTORY", "BE_RECIPE_BOM", "BE_LABOUR", "BE_RECOMMENDATIONS")
NEW = {"patterns": "patterns", "inventory": "inventory", "recipe_bom": "item-demand", "labour": "labour",
       "recommendations": "recommendations"}  # fmt: skip


class Pub:
    def __init__(self) -> None:
        self.posted: list[tuple[str, dict]] = []

    def post_result(self, kind: str, payload: dict) -> None:
        self.posted.append((kind, payload))


def _run(monkeypatch, on: bool):
    for f in FLAGS:
        monkeypatch.setenv(f, "1" if on else "0")
    pub = Pub()
    report = Orchestrator(all_engines(), publisher=pub, signal_store=SignalStore()).run(full_snapshot(), publish=True)  # type: ignore[arg-type]
    return report, pub.posted


@pytest.fixture(scope="module")
def both():
    mp = pytest.MonkeyPatch()
    try:
        off = _run(mp, False)
        on = _run(mp, True)
    finally:
        mp.undo()
    return off, on


def test_on_they_complete_and_publish_their_own_kinds(both) -> None:
    _, (report, posted) = both
    kinds = [k for k, _ in posted]
    for engine, kind in NEW.items():
        assert report.status[engine] == "completed", (engine, report.warnings.get(engine))
        assert kinds.count(kind) == 1
        doc = dict(posted)[kind]
        assert doc["run"]["engine_name"] == engine and doc["run"]["result_version"]  # the C-055 envelope
    assert "insights" in kinds and kinds.count("insights") == 1  # recommendations no longer writes insights
    inv = dict(posted)["inventory"]
    assert {i["demand_basis"] for i in inv["items"]} == {"forecast"}  # recipe_bom's forecast demand reached it
    rec = dict(posted)["recommendations"]
    assert set(rec["sources_used"]) >= {"alerts", "inventory", "labour"}


def test_off_by_default_they_are_skipped_and_the_rest_is_unchanged(both) -> None:
    (off_report, off_posted), (on_report, on_posted) = both
    assert all(off_report.status[e] == "skipped" for e in NEW)
    assert not set(NEW.values()) & {k for k, _ in off_posted}
    others = [e for e in off_report.status if e not in NEW]
    assert {e: off_report.status[e] for e in others} == {e: on_report.status[e] for e in others}
    strip = lambda d: {k: v for k, v in d.items() if k != "run"}  # noqa: E731
    off_docs = {k: strip(v) for k, v in off_posted if k not in NEW.values()}
    on_docs = {k: strip(v) for k, v in on_posted if k not in NEW.values()}
    assert off_docs.keys() == on_docs.keys()
    assert off_docs["forecasts"] == on_docs["forecasts"]  # the forecast is identical with the new engines on
