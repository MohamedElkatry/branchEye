"""Forecast F3: per-branch model selection on shared selection folds, the holdout gate against seasonal naive,
fallbacks, and the stored report. Gate: no model is served without passing."""

import pandas as pd
import pytest

from contracts.results import ForecastResult, ForecastSelection
from engines.base import RunContext
from engines.forecast.baselines import ModelError
from engines.forecast.engine import ForecastEngine
from engines.forecast.models import CANDIDATES, SEASONAL_NAIVE, ForecastModel
from engines.forecast.selection import MIN_SHARED_FOLDS, REFERENCE, RULE, select_model

KINDS = {
    "seasonal_naive": "baseline",
    "weekday_mean_4w": "baseline",
    "naive": "baseline",
    "theta": "candidate",
    "auto_arima": "candidate",
    "lightgbm_detrended": "experimental",
}
SEL = [pd.Timestamp("2023-03-01") + pd.Timedelta(days=7 * i) for i in range(8)]
HOLD = [pd.Timestamp("2023-06-01"), pd.Timestamp("2023-06-08")]


def _errors(sel: dict[str, list[float]], hold: dict[str, list[float]], failed=()) -> pd.DataFrame:
    """Two scored days per fold; abs_error = the given fold error, scale 1, so fold MASE = that number."""
    rows = []
    for split, origins, table in (("selection", SEL, sel), ("holdout", HOLD, hold)):
        for name, errs in table.items():
            for origin, err in zip(origins, errs, strict=False):
                for h in (1, 2):
                    rows.append((name, split, origin, origin + pd.Timedelta(days=h), h, 100.0, 100.0 + err, err, 1.0))
    e = pd.DataFrame(
        rows, columns=["method", "split", "origin", "date", "horizon", "actual", "forecast", "abs_error", "scale"]
    )
    e.attrs["failed"] = list(failed)
    return e


SN = [10.0] * 8


def test_lowest_shared_selection_mase_among_stable_models_is_chosen():
    sel = {"seasonal_naive": SN, "weekday_mean_4w": [9.0] * 8, "theta": [7.0] * 8}
    hold = {"seasonal_naive": [10, 10], "weekday_mean_4w": [9, 9], "theta": [8, 8]}
    s = select_model(_errors(sel, hold), KINDS)
    assert (s.decision, s.chosen, s.served, s.rule) == ("selected", "theta", "theta", RULE)
    ranks = {c.method: c.rank for c in s.candidates}
    assert ranks == {"theta": 1, "weekday_mean_4w": 2, "seasonal_naive": 3}
    assert s.shared_selection_folds == 8 and s.shared_holdout_folds == 2
    assert (s.chosen_holdout_mase, s.reference_holdout_mase) == (8.0, 10.0)


def test_the_holdout_never_changes_the_ranking():
    sel = {"seasonal_naive": SN, "weekday_mean_4w": [9.0] * 8, "theta": [7.0] * 8}
    good = select_model(_errors(sel, {"seasonal_naive": [10, 10], "weekday_mean_4w": [9, 9], "theta": [8, 8]}), KINDS)
    bad = select_model(_errors(sel, {"seasonal_naive": [1, 1], "weekday_mean_4w": [50, 50], "theta": [50, 50]}), KINDS)
    strip = lambda s: [(c.method, c.rank, c.selection_mase, c.win_share) for c in s.candidates]  # noqa: E731
    assert strip(good) == strip(bad) and good.chosen == bad.chosen == "theta"
    assert good.served == "theta" and bad.served == REFERENCE  # only the gate outcome differs


def test_a_chosen_model_failing_the_holdout_falls_back_to_the_best_baseline():
    sel = {"seasonal_naive": SN, "weekday_mean_4w": [9.0] * 8, "theta": [7.0] * 8}
    hold = {"seasonal_naive": [10, 10], "weekday_mean_4w": [9, 9], "theta": [12, 12]}
    s = select_model(_errors(sel, hold), KINDS)
    assert (s.decision, s.chosen, s.served) == ("fallback_baseline", "theta", "weekday_mean_4w")


def test_no_model_is_served_without_passing_the_gate():
    sel = {"seasonal_naive": SN, "weekday_mean_4w": [9.0] * 8, "theta": [7.0] * 8}
    hold = {"seasonal_naive": [10, 10], "weekday_mean_4w": [10, 10], "theta": [12, 12]}  # a tie does not pass
    s = select_model(_errors(sel, hold), KINDS)
    assert (s.decision, s.chosen, s.served) == ("seasonal_naive", "theta", REFERENCE)


def test_experimental_models_are_never_served():
    sel = {"seasonal_naive": SN, "lightgbm_detrended": [1.0] * 8}
    hold = {"seasonal_naive": [10, 10], "lightgbm_detrended": [1, 1]}
    s = select_model(_errors(sel, hold), KINDS)
    lgbm = next(c for c in s.candidates if c.method == "lightgbm_detrended")
    assert s.served == REFERENCE and not lgbm.eligible and "experimental" in (lgbm.reason or "")


def test_short_history_allows_baselines_only():
    sel = {"seasonal_naive": SN, "weekday_mean_4w": [9.0] * 8, "theta": [7.0] * 8}
    hold = {"seasonal_naive": [10, 10], "weekday_mean_4w": [9, 9], "theta": [8, 8]}
    s = select_model(_errors(sel, hold), KINDS, baselines_only=True)
    assert (s.chosen, s.served) == ("weekday_mean_4w", "weekday_mean_4w")


def test_a_model_with_failed_folds_is_not_eligible_and_a_holdout_failure_fails_the_gate():
    sel = {"seasonal_naive": SN, "theta": [7.0] * 8, "auto_arima": [6.0] * 8}
    hold = {"seasonal_naive": [10, 10], "theta": [8, 8], "auto_arima": [5, 5]}
    s = select_model(_errors(sel, hold, failed=[("auto_arima", "selection", SEL[0])]), KINDS)
    assert s.chosen == "theta" and not next(c for c in s.candidates if c.method == "auto_arima").eligible
    s2 = select_model(
        _errors(sel, hold, failed=[("theta", "holdout", HOLD[0])]), {**KINDS, "auto_arima": "experimental"}
    )
    assert (s2.chosen, s2.served) == ("theta", REFERENCE)


def test_an_unstable_model_is_not_ranked_even_with_a_lower_mean():
    sel = {"seasonal_naive": SN, "theta": [1.0, 1.0, 1.0, 12.0, 12.0, 12.0, 12.0, 12.0]}  # mean 7.9, wins 3/8
    hold = {"seasonal_naive": [10, 10], "theta": [1, 1]}
    s = select_model(_errors(sel, hold), KINDS)
    theta = next(c for c in s.candidates if c.method == "theta")
    assert not theta.stable and theta.rank is None and theta.win_share == 0.375 and s.served == REFERENCE


def test_scores_use_only_folds_every_eligible_model_has():
    sel = {"seasonal_naive": SN, "theta": [7.0] * 8, "auto_arima": [99.0, 99.0, 99.0] + [6.0] * 5}
    hold = {"seasonal_naive": [10, 10], "theta": [8, 8], "auto_arima": [5, 5]}
    e = _errors(sel, hold)
    e = e[~((e["method"] == "auto_arima") & e["origin"].isin(SEL[:3]))]  # auto_arima missing 3 early folds
    s = select_model(e, KINDS)
    assert s.shared_selection_folds == 5 and s.chosen == "auto_arima"
    assert next(c for c in s.candidates if c.method == "auto_arima").selection_mase == 6.0


def test_too_few_shared_folds_serves_seasonal_naive():
    e = _errors({"seasonal_naive": SN, "theta": [1.0] * 8}, {"seasonal_naive": [10, 10], "theta": [1, 1]})
    e = e[~((e["split"] == "selection") & e["origin"].isin(SEL[MIN_SHARED_FOLDS - 1 :]))]
    s = select_model(e, KINDS)
    assert s.served == REFERENCE and s.decision == "seasonal_naive" and "shared selection folds" in s.reason


def test_ties_are_broken_by_name_deterministically():
    sel = {"seasonal_naive": SN, "theta": [7.0] * 8, "auto_arima": [7.0] * 8}
    hold = {"seasonal_naive": [10, 10], "theta": [8, 8], "auto_arima": [8, 8]}
    assert select_model(_errors(sel, hold), KINDS).chosen == "auto_arima"


def test_report_matches_the_contract():
    sel = {"seasonal_naive": SN, "theta": [7.0] * 8}
    s = select_model(_errors(sel, {"seasonal_naive": [10, 10], "theta": [8, 8]}), KINDS)
    assert ForecastSelection.model_validate(s.model_dump(mode="json")) == s


# ---------------------------------------------------------------- the engine
@pytest.fixture(scope="module")
def run(snapshot):
    return ForecastResult.model_validate(
        ForecastEngine().run(RunContext(run_id="run_f3", snapshot=snapshot, outputs={})).result
    )


def test_every_branch_carries_a_selection_report_and_serves_it(run):
    for b in run.branches:
        s = b.selection
        assert s is not None and b.model == s.served and b.model_version == f"{s.served}@{ForecastEngine.version}"
        assert {c.method for c in s.candidates} == set(CANDIDATES)
        assert CANDIDATES[s.served].kind != "experimental"
    assert run.forecast_version == f"forecast@{ForecastEngine.version}"


def test_a_served_model_other_than_seasonal_naive_passed_the_gate(run):
    for b in run.branches:
        s = b.selection
        assert s is not None
        if s.served != REFERENCE:
            assert s.decision in ("selected", "fallback_baseline")
            served = next(c for c in s.candidates if c.method == s.served)
            assert served.holdout_mase is not None and s.reference_holdout_mase is not None
            assert served.holdout_mase < s.reference_holdout_mase and served.stable and served.eligible


def test_model_points_are_labelled_and_untraced(run):
    by_branch = {b.branch_id: b for b in run.branches}
    for p in run.points:
        if by_branch[p.branch_id].model == REFERENCE:
            assert p.method in ("last_week", "earlier_week", "recent_mean") and p.source_date is not None
        else:
            assert p.method == "model" and p.source_date is None and p.point >= 0


def test_short_history_tenant_serves_seasonal_naive_with_a_reason(mock_http):
    from clients.dotnet_client import DotNetClient
    from data.snapshot import build_snapshot

    snap = build_snapshot(
        DotNetClient("http://mock", "multi-pos-token", page_size=20000, http=mock_http, tenant_id="demo-multi-pos")
    )
    res = ForecastResult.model_validate(ForecastEngine().run(RunContext("r", snap, {})).result)
    assert all(
        b.selection is not None and b.selection.decision == "not_backtested" and b.model == REFERENCE
        for b in res.branches
    )


def test_a_selected_model_failing_on_the_live_history_falls_back(snapshot, monkeypatch):
    import engines.forecast.engine as eng

    def broken(trusted, closed, cutoff, horizon):
        raise ModelError("did not converge")

    picked = ForecastSelection(rule=RULE, decision="selected", chosen="theta", served="theta", reason="test")
    monkeypatch.setattr(eng, "select_model", lambda errors, kinds, baselines_only=False: picked)
    monkeypatch.setitem(eng.CANDIDATES, "theta", ForecastModel("theta", broken, "candidate", 56))
    monkeypatch.setattr(ForecastEngine, "evaluated_models", (SEASONAL_NAIVE,))
    out = ForecastEngine().run(RunContext("r", snapshot, {}))
    res = ForecastResult.model_validate(out.result)
    assert all(
        b.model == REFERENCE and b.selection is not None and b.selection.decision == "live_fit_failed"
        for b in res.branches
    )
    assert any("theta failed on the live history" in w for w in out.warnings)


def test_selection_is_deterministic(run, snapshot):
    again = ForecastResult.model_validate(
        ForecastEngine().run(RunContext(run_id="run_f3", snapshot=snapshot, outputs={})).result
    )
    assert [b.selection for b in again.branches] == [b.selection for b in run.branches]
    assert again.points == run.points
