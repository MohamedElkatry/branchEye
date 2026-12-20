"""Step 5b / C-002 (orders and aov targets), C-006 (filtered read of published results) and the orchestrator
publishing a run's extra results. Mock .NET and demo data: these prove the code, not accuracy."""

from __future__ import annotations

import pytest

from contracts.results import ForecastResult
from engines.forecast import targets as tg

pytest.importorskip("statsmodels")


def test_targets_default_to_net_sales_and_are_checked() -> None:
    from engines.forecast import versioning

    assert tg.parse({}) == ("net_sales",)
    assert tg.parse({"BE_FORECAST_TARGETS": "aov, orders"}) == ("net_sales", "orders", "aov")
    assert tg.parse({"BE_FORECAST_TARGETS": "orders"}) == ("net_sales", "orders")
    with pytest.raises(ValueError, match="aov needs orders"):
        tg.parse({"BE_FORECAST_TARGETS": "net_sales,aov"})
    with pytest.raises(ValueError, match="unknown targets"):
        tg.parse({"BE_FORECAST_TARGETS": "covers"})
    assert "targets" not in versioning.config()  # the default config hash is unchanged


@pytest.fixture(scope="module")
def three_targets(snapshot):
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    only_sales = ForecastEngine().run(RunContext(run_id="r1", snapshot=snapshot, outputs={}))
    engine = ForecastEngine()
    engine.targets = ("net_sales", "orders", "aov")
    return only_sales, engine.run(RunContext(run_id="r2", snapshot=snapshot, outputs={}))


def test_one_valid_forecast_result_per_target(three_targets) -> None:
    only_sales, out = three_targets
    assert out.result is not None and only_sales.result is not None
    assert out.result["output_hash"] == only_sales.result["output_hash"]  # net_sales is unchanged
    assert not only_sales.extra_results
    kinds = [k for k, _ in out.extra_results]
    assert kinds == ["forecasts", "forecasts"]
    res = {r.target: r for r in (ForecastResult.model_validate(p) for _, p in out.extra_results)}
    assert set(res) == {"orders", "aov"}
    assert res["orders"].unit == "count" and res["aov"].unit == "money"
    assert all(p.target == "orders" for p in res["orders"].points)
    assert res["aov"].evaluation_status == "not_backtested"
    assert all(p.lower is None and p.upper is None for p in res["aov"].points)
    assert all(b.intervals is None or not b.intervals.accepted for b in res["aov"].branches)


def test_aov_is_forecast_net_sales_over_forecast_orders(three_targets) -> None:
    _, out = three_targets
    sales = {(p["branch_id"], p["date"]): p["point"] for p in out.result["points"]}
    res = {p["target"]: p for _, p in out.extra_results}
    orders = {(p["branch_id"], p["date"]): p["point"] for p in res["orders"]["points"]}
    assert res["aov"]["points"]
    for p in res["aov"]["points"]:
        key = (p["branch_id"], p["date"])
        assert orders[key] > 0
        assert p["point"] == pytest.approx(round(sales[key] / orders[key], 2))
    closed = [k for k, v in orders.items() if v <= 0]
    assert not {(p["branch_id"], p["date"]) for p in res["aov"]["points"]} & set(closed)


def test_data_without_orders_publishes_net_sales_only_and_says_why(snapshot, monkeypatch) -> None:
    from engines.base import RunContext
    from engines.forecast.engine import ForecastEngine

    ctx = RunContext(run_id="r", snapshot=snapshot, outputs={})
    monkeypatch.setattr(ctx.marts, "branch_daily", ctx.marts.branch_daily.drop(columns=["orders"]))
    engine = ForecastEngine()
    engine.targets = ("net_sales", "orders", "aov")
    out = engine.run(ctx)
    assert out.result is not None and not out.extra_results
    assert any("not published: the data has no order counts" in w for w in out.warnings)


def test_mock_filters_published_results(mock_http) -> None:
    """C-006 on the mock: target, branch and issue-date filters (the .NET endpoint must behave the same)."""
    from clients.dotnet_client import DotNetClient

    client = DotNetClient("http://mock", "multi-pos-token", http=mock_http, tenant_id="demo-multi-pos")

    def body(target: str, branch: str, created: str) -> dict:
        return {"target": target, "branches": [{"branch_id": branch}], "run": {"created_at": created}}

    kind = "forecasts-filter-test"
    client.post_result(kind, body("net_sales", "b1", "2026-11-01T08:00:00+00:00"))
    client.post_result(kind, body("orders", "b1", "2026-11-20T08:00:00+00:00"))
    client.post_result(kind, body("net_sales", "b2", "2026-12-01T08:00:00+00:00"))
    assert len(client.published_results(kind)) == 3
    assert [r["target"] for r in client.published_results(kind, target="orders")] == ["orders"]
    assert len(client.published_results(kind, branch_id="b1")) == 2
    got = client.published_results(kind, target="net_sales", issued_from="2026-11-15")
    assert [r["branches"][0]["branch_id"] for r in got] == ["b2"]
    assert len(client.published_results(kind, issued_to="2026-11-20")) == 2


def test_orchestrator_publishes_extra_results_and_a_failed_extra_is_a_warning(snapshot) -> None:
    from connect.orchestrator import Orchestrator
    from engines.base import Engine, EngineOutput

    class Two(Engine):
        name = "two"
        result_kind = "main"

        def run(self, ctx):
            return EngineOutput(result={"a": 1}, extra_results=[("extra", {"b": 2}), ("broken", {"c": 3})])

    posted: list[str] = []

    class Publisher:
        def post_result(self, kind, payload):
            if kind == "broken":
                raise RuntimeError("404 not found")
            posted.append(kind)

    report = Orchestrator([Two()], publisher=Publisher()).run(snapshot, publish=True)  # type: ignore[arg-type]
    assert report.status["two"] == "completed" and posted == ["main", "extra"]
    assert any("broken result not published" in w for w in report.warnings["two"])


def test_aov_branch_without_orders_forecast_is_excluded_with_the_reason() -> None:
    from contracts.results import ForecastBranch

    b = ForecastBranch.model_construct(branch_id="x", status="forecast", model="theta", reasons=[], selection=None)
    branches, points = tg.aov([b], [], [], [], "0.14.0")
    assert branches[0].status == "excluded" and "orders not forecast" in branches[0].reasons
    assert not points
