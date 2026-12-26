from datetime import date

from connect.insight_builder import build_insights
from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from contracts.common import Period, Scope
from contracts.signals import Signal
from engines.base import Engine, EngineOutput
from engines.registry import all_engines


def test_plan_respects_dependencies():
    order = Orchestrator(all_engines()).plan()
    assert order.index("metrics") < order.index("forecast") < order.index("inventory")
    assert order.index("insight_builder") < order.index("recommendations")


def test_failure_is_isolated_and_dependents_skip(snapshot):
    class Boom(Engine):
        name = "boom"
        requires = ("sales",)

        def run(self, ctx):
            raise RuntimeError("bad")

    class Child(Engine):
        name = "child"
        depends_on = ("boom",)

        def run(self, ctx):
            return EngineOutput()

    report = Orchestrator([Boom(), Child()]).run(snapshot)
    assert report.status == {"boom": "failed", "child": "skipped"}


def test_missing_capability_skips(snapshot):
    class NeedsAppointments(Engine):
        name = "salon"
        requires = ("appointments",)

        def run(self, ctx):
            return EngineOutput()

    report = Orchestrator([NeedsAppointments()]).run(snapshot)
    assert report.status["salon"] == "skipped"


def _sig(type_, branch, start, end, **kw):
    return Signal(
        type=type_,
        engine="test",
        engine_version="0",
        tenant_id="t",
        input_snapshot_id="s",
        scope=Scope(branch_id=branch, **kw.pop("scope", {})),
        period=Period(start=date.fromisoformat(start), end=date.fromisoformat(end)),
        **kw,
    )


def test_signal_store_and_insight_builder_join_related_signals():
    store = SignalStore()
    store.add(
        [
            _sig(
                "waste_spike",
                "8",
                "2023-06-01",
                "2023-06-30",
                observed=843.55,
                expected=410.0,
                scope={"category": "Bakery"},
            ),
            _sig(
                "over_ordering",
                "8",
                "2023-06-01",
                "2023-06-30",
                details={"suggested_cut": 12},
                scope={"item_id": "BK01"},
            ),
            _sig("over_ordering", "3", "2023-06-01", "2023-06-30"),  # other branch: must not join
        ]
    )
    june = (date(2023, 6, 1), date(2023, 6, 30))
    assert len(store.query("t", branch_id="8", overlaps=june)) == 2
    insights = build_insights(store.query("t"))
    assert len(insights) == 1
    assert insights[0].params["suggested_cut"] == 12 and insights[0].scope.branch_id == "8"


def test_running_one_engine_also_runs_its_optional_inputs() -> None:
    """P2-6: `only=["alerts"]` also runs the engines alerts reads, not just its hard dependencies."""
    orch = Orchestrator(all_engines())
    alone = orch.plan(only=["alerts"])
    for dep in ("anomaly", "product_performance", "forecast", "metrics"):
        assert dep in alone and alone.index(dep) < alone.index("alerts")
    assert "weekly_summary" not in alone and "strategic_assessment" not in alone  # only inputs, never consumers
    assert orch.plan(only=["metrics"]) == ["metrics"]
    assert set(orch.plan(only=["weekly_summary"])) >= {"alerts", "forecast_screen", "menu_engineering"}
