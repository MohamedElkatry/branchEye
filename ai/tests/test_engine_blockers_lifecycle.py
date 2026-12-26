"""P0-3 (C-054): missing data never resolves an alert. SYNTHETIC data (the multi-POS mock with a planted drop)."""

from __future__ import annotations

import pytest

from contracts.results import AlertsResult
from engines.alerts import engine as al
from engines.anomaly.engine import AnomalyEngine
from engines.base import EngineOutput, RunContext
from engines.product_performance.engine import ProductPerformanceEngine
from tests.test_anomaly import _snapshot as planted_snapshot

DROP = [("fdx:RUH-01", "2024-08-24", 2, 0.35)]  # a two-day drop at the end of the data
BRANCH = "fdx:RUH-01"


class Reader:
    """The published alerts results of one tenant, oldest first (what .NET serves for GET /ai/results/alerts)."""

    def __init__(self) -> None:
        self.docs: list[dict] = []

    def published_results(self, kind: str, **filters):
        return list(self.docs) if kind == "alerts" else []


def _done(**data) -> EngineOutput:
    return EngineOutput(status="completed", data=data)


def _run(snap, reader, n: int, anomaly: bool = True, publish: bool = True) -> AlertsResult:
    ctx = RunContext(run_id=f"run{n}", snapshot=snap, outputs={}, results_reader=reader)
    outputs = {"metrics": _done(), "forecast": _done(accuracy={})}
    if anomaly:
        outputs["anomaly"] = AnomalyEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    outputs["product_performance"] = ProductPerformanceEngine().run(RunContext(run_id="r", snapshot=snap, outputs={}))
    ctx.outputs.update(outputs)
    out = al.AlertsEngine().run(ctx)
    if publish:
        reader.docs.append(out.result)
    return AlertsResult.model_validate(out.result)


def _drop(res: AlertsResult):
    return next((a for a in res.items if a.branch_id == BRANCH and a.type == "sales_drop"), None)


def _states(a) -> list[str]:
    return [t.state for t in a.state_history]


@pytest.fixture(scope="module")
def good():
    return planted_snapshot(DROP)


@pytest.fixture(scope="module")
def quiet():
    return planted_snapshot([])


def _outage(days: int):
    probe = planted_snapshot(DROP)
    last = sorted(set(probe.tables["sales-lines"]["business_date"]))[-days:]
    return planted_snapshot(DROP, drop_days=[(BRANCH, d) for d in last])


def test_new_then_active_with_its_history(good) -> None:
    reader = Reader()
    first = _run(good, reader, 1)
    a = _drop(first)
    assert a is not None and a.state == "new" and _states(a) == ["new"] and a.first_seen == good.window[1]
    assert first.lifecycle_basis == "previous_result" and first.resolved_items == []
    second = _drop(_run(good, reader, 2))
    assert second.state == "active" and _states(second) == ["new", "active"] and second.first_seen == a.first_seen
    third = _drop(_run(good, reader, 3))
    assert _states(third) == ["new", "active"]  # an unchanged state adds no history line


def test_a_pos_outage_keeps_the_alert_open_and_never_resolves_it(good) -> None:
    reader = Reader()
    _run(good, reader, 1)
    _run(good, reader, 2)
    res = _run(_outage(6), reader, 3)  # the branch sent nothing for six days
    a = _drop(res)
    assert a is not None, "the open alert disappeared from the run"
    assert a.state == "monitoring_unavailable" and a.monitoring_status == "insufficient_data"
    assert a.monitoring_reason == "stale_data" and a.resolved_at is None
    assert _states(a) == ["new", "active", "monitoring_unavailable"]
    assert not [r for r in res.resolved_items if r.alert_id == a.alert_id]
    assert res.summary.monitoring_unavailable >= 1
    cov = next(c for c in res.branch_coverage if c.branch_id == BRANCH)
    assert cov.status == "insufficient_data"
    again = _drop(_run(_outage(6), reader, 4))  # still down: still open, no duplicate history line
    assert again.state == "monitoring_unavailable" and _states(again) == ["new", "active", "monitoring_unavailable"]


def test_data_restored_re_evaluates_and_the_alert_is_active_again(good) -> None:
    reader = Reader()
    _run(good, reader, 1)
    _run(_outage(6), reader, 2)
    a = _drop(_run(good, reader, 3))
    assert a.state == "active" and a.monitoring_status == "ok" and a.monitoring_reason is None
    assert _states(a) == ["new", "monitoring_unavailable", "active"]
    assert a.state_history[-1].reason == "monitoring_restored"


def test_a_partial_day_is_evaluated_but_four_missing_days_are_not(good) -> None:
    reader = Reader()
    _run(good, reader, 1)
    short = _drop(_run(_outage(2), reader, 2))  # two tail days missing: the window still has the data to judge
    assert short is not None and short.state in ("active", "new") and short.monitoring_status == "ok"
    gone = _drop(_run(_outage(4), reader, 3))  # four tail days missing: more than the lag a window tolerates
    assert gone is not None and gone.state == "monitoring_unavailable" and gone.resolved_at is None


def test_resolved_only_by_an_evaluated_run_and_reopened_when_it_returns(good, quiet) -> None:
    reader = Reader()
    _run(good, reader, 1)
    res = _run(quiet, reader, 2)  # fully evaluated, the drop is gone
    assert _drop(res) is None
    (r,) = [x for x in res.resolved_items if x.type == "sales_drop" and x.branch_id == BRANCH]
    assert r.state == "resolved" and r.resolved_at == quiet.window[1] and _states(r)[-1] == "resolved"
    assert r.state_history[-1].reason == "no_longer_found"
    later = _run(quiet, reader, 3)  # kept in resolved_items for a while
    assert [x.alert_id for x in later.resolved_items] == [r.alert_id] or r.alert_id in {
        x.alert_id for x in later.resolved_items
    }
    back = _drop(_run(good, reader, 4))
    assert back.state == "reopened" and back.resolved_at is None and _states(back)[-2:] == ["resolved", "reopened"]


def test_a_source_engine_that_did_not_run_does_not_resolve_its_alerts(good) -> None:
    reader = Reader()
    _run(good, reader, 1)
    res = _run(good, reader, 2, anomaly=False)  # the anomaly engine failed this run
    a = _drop(res)
    assert a is not None and a.state == "monitoring_unavailable" and a.monitoring_status == "monitoring_unavailable"
    assert a.monitoring_reason == "source_not_run" and a.resolved_at is None and not res.resolved_items


def test_without_a_reader_nothing_is_inferred_from_absence(good) -> None:
    ctx_result = _run(good, None, 1, publish=False)
    assert ctx_result.lifecycle_basis == "none" and ctx_result.resolved_items == []
    assert any("no results reader" in w for w in ctx_result.run.warnings)
    assert _drop(ctx_result).state == "new"


def test_an_unreadable_history_is_a_warning_not_a_crash(good) -> None:
    class Broken:
        def published_results(self, kind, **filters):
            raise RuntimeError("down")

    res = _run(good, Broken(), 1, publish=False)
    assert res.lifecycle_basis == "none" and any("previous result not read" in w for w in res.run.warnings)


def test_an_alert_of_an_unknown_branch_is_never_resolved_by_absence(good) -> None:
    reader = Reader()
    first = _run(good, reader, 1)
    doc = dict(reader.docs[-1])
    ghost = first.items[0].model_copy(update={"branch_id": "ghost", "alert_id": "alr_ghost"}).model_dump(mode="json")
    reader.docs[-1] = {**doc, "items": [*doc["items"], ghost]}
    res = _run(good, reader, 2)
    g = next(a for a in res.items if a.alert_id == "alr_ghost")
    assert g.state == "monitoring_unavailable" and g.resolved_at is None
