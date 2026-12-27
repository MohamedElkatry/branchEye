"""P1-2 (C-056): the forecast screen has a row for every branch. SYNTHETIC data."""

from __future__ import annotations

from engines.forecast_screen import engine as fs
from tests.test_forecast_screen import _ctx, _fc, _result, _scope, snap  # noqa: F401  (the fixture)


def test_every_branch_of_the_snapshot_has_a_row(snap) -> None:  # noqa: F811
    fc = _fc(snap, {"fdx:RUH-01": [100.0] * 7}, excluded=("sq:DXB-07",))  # JED-02 is not in the forecast at all
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, fc)))
    rows = {s.branch_id: s for s in res.scopes if s.scope == "branch"}
    assert set(rows) == {"fdx:RUH-01", "fdx:JED-02", "sq:DXB-07"}
    assert rows["fdx:RUH-01"].status == "available" and rows["fdx:RUH-01"].days
    ex = rows["sq:DXB-07"]
    assert (
        ex.status == "excluded"
        and ex.days == []
        and ex.next_7_net_sales is None
        and ex.branches_missing == ["sq:DXB-07"]
    )
    gone = rows["fdx:JED-02"]
    assert gone.status == "not_forecast" and gone.status_reasons == ["no_forecast_result"] and gone.days == []
    net = _scope(res, None)
    assert set(net.branches_missing) == {"sq:DXB-07", "fdx:JED-02"} and net.branches_included == ["fdx:RUH-01"]
    assert res.scopes[-1].scope == "network"


def test_the_reasons_the_forecast_gave_are_kept(snap) -> None:  # noqa: F811
    fc = _fc(snap, {"fdx:RUH-01": [100.0] * 7, "fdx:JED-02": [50.0] * 7}, excluded=("sq:DXB-07",))
    fc.result["branches"][-1]["reasons"] = ["no_sales_in_last_28_days"]
    row = next(s for s in _result(fs.ForecastScreenEngine().run(_ctx(snap, fc))).scopes if s.branch_id == "sq:DXB-07")
    assert row.status_reasons == ["no_sales_in_last_28_days"]


def test_a_new_branch_says_short_history_and_its_accuracy_is_collecting(snap) -> None:  # noqa: F811
    fc = _fc(snap, {"fdx:RUH-01": [100.0] * 7, "fdx:JED-02": [50.0] * 7})
    fc.result["branches"][1].update(status="short_history", reasons=["history_days:21"])
    res = _result(fs.ForecastScreenEngine().run(_ctx(snap, fc)))
    row = next(s for s in res.scopes if s.branch_id == "fdx:JED-02")
    assert row.status == "short_history" and row.status_reasons == ["history_days:21"] and row.days
    assert row.accuracy.status in ("collecting", "off")


def test_an_unserved_branch_is_never_steady(snap) -> None:  # noqa: F811
    from engines.strategic_assessment import engine as sa

    doc = _result(
        fs.ForecastScreenEngine().run(_ctx(snap, _fc(snap, {"fdx:RUH-01": [1.0] * 7}, excluded=("sq:DXB-07",))))
    )
    docs = {"forecast-screen": doc.model_dump(mode="json")}
    assert sa.StrategicAssessmentEngine._no_input(docs["forecast-screen"], "sq:DXB-07") is True
    assert sa.StrategicAssessmentEngine._no_input(docs["forecast-screen"], "fdx:RUH-01") is False
    assert sa.StrategicAssessmentEngine._no_input(None, "fdx:RUH-01") is True
