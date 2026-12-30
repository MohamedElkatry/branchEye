"""Two clients whose branches, products and orders carry the SAME ids, served by one process, one after the other
(docs/plans/AI_FULL_CHECK.md, tenant isolation). SYNTHETIC: every row is chosen here."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pandas as pd
import pytest

from clients.dotnet_client import DotNetClient
from connect.orchestrator import Orchestrator
from connect.signal_store import SignalStore
from data.snapshot import Snapshot, TenantMismatch
from engines.anomaly.engine import AnomalyEngine
from engines.base import RunContext
from engines.forecast.engine import ForecastEngine
from engines.registry import all_engines
from tests.mini_tenant import START, build, count, day, stock_tables

DAYS = 70
FLAGS = ("BE_PATTERNS", "BE_INVENTORY", "BE_RECIPE_BOM", "BE_LABOUR", "BE_RECOMMENDATIONS")


def _tenant(name: str, price: float, fall: str | None, stock: float) -> Snapshot:
    """Branches "1" and "2" sell product "P" at the client's own price; `fall` sells 40% as much in the last 5 days."""

    def sales(branch: str) -> Any:
        first = pd.Timestamp(START)

        def rows(d: pd.Timestamp) -> list[tuple[int, str, float, float]]:
            k = (d - first).days
            n = 20 + 2 * d.day_of_week + k % 3
            n = round(n * 0.4) if branch == fall and k >= DAYS - 5 else n
            return [(9 + i % 12, "P", 1, price) for i in range(n)]

        return rows

    counts = [count(b, stock, day(START, DAYS - 1)) for b in "12"]
    return build(
        {b: sales(b) for b in "12"},
        days=DAYS,
        countries={"1": "US", "2": "US"},
        tenant=name,
        extra={**stock_tables(), "stock-counts": counts},
    )


class Store:
    """.NET's results store, by tenant."""

    def __init__(self) -> None:
        self.posted: dict[str, list[tuple[str, dict[str, Any]]]] = {}

    def of(self, tenant: str) -> Any:
        posted = self.posted.setdefault(tenant, [])

        class Client:
            def post_result(self, kind: str, payload: dict[str, Any]) -> None:
                posted.append((kind, payload))

        return Client()


def _strip(doc: Any) -> Any:
    """Without what every run has of its own: its id, its time, and the ids of the results it read."""
    if isinstance(doc, dict):
        own = ("created_at", "result_version", "input_result_ids")
        return {k: _strip(v) for k, v in doc.items() if k not in own and not k.endswith("run_id")}
    return [_strip(x) for x in doc] if isinstance(doc, list) else doc


@pytest.fixture(scope="module")
def runs() -> Any:
    mp = pytest.MonkeyPatch()
    for f in FLAGS:
        mp.setenv(f, "1")
    try:
        snaps = {"alpha": _tenant("alpha", 11.0, "1", 5000.0), "beta": _tenant("beta", 97.0, "2", 40.0)}
        signals, out = SignalStore(), []
        for name in ("alpha", "beta", "alpha", "beta"):
            store = Store()
            report = Orchestrator(all_engines(), signal_store=signals, publisher=store.of(name)).run(
                snaps[name], publish=True
            )
            assert not [e for e, s in report.status.items() if s == "failed"], report.warnings
            out.append((name, dict(store.posted[name])))
    finally:
        mp.undo()
    return snaps, out, signals


def test_a_clients_results_do_not_depend_on_who_ran_before(runs) -> None:
    _, out, _ = runs
    for first, second in ((0, 2), (1, 3)):
        assert out[first][1].keys() == out[second][1].keys()
        for kind, doc in out[first][1].items():
            assert _strip(doc) == _strip(out[second][1][kind]), (out[first][0], kind)


def test_every_result_names_its_own_client_and_holds_its_own_numbers(runs) -> None:
    snaps, out, signals = runs
    for name, docs in out:
        other = "beta" if name == "alpha" else "alpha"
        for kind, doc in docs.items():
            assert doc["run"]["tenant_id"] == name, kind
            assert other not in json.dumps(doc), kind  # no id, snapshot or text of the other client
        mean = snaps[name].tables["sales-lines"].groupby(["branch_id", "business_date"])["net_amount"].sum().mean()
        points = [p["point"] for p in docs["forecasts"]["points"]]
        assert 0.5 * mean < sum(points) / len(points) < 1.6 * mean, name  # the two clients are ~9 times apart
        fell = {a["branch_id"] for a in docs["alerts"]["items"] if a["type"] == "sales_drop"}
        assert fell == {"1" if name == "alpha" else "2"}, name
        assert {s.tenant_id for s in signals.query(name)} == {name}


# ---------------------------------------------------------------- .NET answers with another client's documents
def _reader(docs: list[dict[str, Any]]) -> DotNetClient:
    http = httpx.Client(
        base_url="http://dotnet", transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"items": docs}))
    )
    return DotNetClient("http://dotnet", "t", http=http, tenant_id="alpha")


def test_the_client_refuses_results_of_another_tenant() -> None:
    mine, foreign, unnamed = {"run": {"tenant_id": "alpha"}}, {"run": {"tenant_id": "beta"}}, {"target": "net_sales"}
    assert _reader([mine, unnamed]).published_results("forecasts") == [mine, unnamed]
    with pytest.raises(TenantMismatch):
        _reader([mine, foreign]).published_results("forecasts")


@pytest.mark.parametrize("engine", [AnomalyEngine, ForecastEngine])
def test_another_clients_forecasts_are_never_used(runs, engine, monkeypatch) -> None:
    """Same branch ids: read as its own, beta's forecasts would be what alpha is expected to sell."""
    monkeypatch.setattr(ForecastEngine, "use_accuracy", True)
    snaps, _, _ = runs
    beta = snaps["beta"]
    past = Snapshot(snapshot_id="past", capabilities=beta.capabilities, quality=beta.quality, tables={
        k: t[t["business_date"] <= day(START, DAYS - 15)] if "business_date" in t.columns else t
        for k, t in beta.tables.items()})  # fmt: skip
    foreign = ForecastEngine().run(RunContext(run_id="past", snapshot=past, outputs={})).result
    assert foreign is not None and foreign["points"] and foreign["run"]["tenant_id"] == "beta"

    def run(docs: list[dict[str, Any]]) -> Any:
        return engine().run(RunContext(run_id="r", snapshot=snaps["alpha"], outputs={}, results_reader=_reader(docs)))

    got, alone = run([foreign]), run([])
    assert [_strip(s.model_dump(mode="json", exclude={"signal_id", "created_at"})) for s in got.signals] == [
        _strip(s.model_dump(mode="json", exclude={"signal_id", "created_at"})) for s in alone.signals
    ]
    assert not got.extra_results  # nothing scored, so no accuracy result
    assert any("TenantMismatch" in w for w in got.warnings), got.warnings
