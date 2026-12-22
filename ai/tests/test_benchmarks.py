"""Public benchmark loaders and runner (forecast plan step 1). No external data needed: tiny files shaped like the
real ones. The real-data checks skip when data/external is absent (CI): an allowed reason in tests/skip_guard.py."""

from __future__ import annotations

import json
import subprocess
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from eval import forecast_benchmark as fb
from eval.benchmarks import common, recruit, sandwich
from eval.benchmarks.common import LABEL

V071_SOURCE = "812906e3"  # pinned v0.7.1 engine source fingerprint (matches eval/benchmarks/test_freeze.json)


# ---------------------------------------------------------------- sandwich loader
def _write_sandwich(tmp_path):
    receipts = pd.DataFrame(
        {
            "Receipt_ID": ["a", "b", "c", "d", "e"],
            "Store_Num": [7, 7, 7, 9, 7],
            "Date": ["4/1/12", "4/1/12", "4/1/12", "4/1/12", "4/3/12"],  # 4/2/12 missing for store 7
            "Start_Time": ["7:31", "12:05", "12:40", "9:00", "0:15"],
            "End_Time": ["7:31", "12:05", "12:41", "9:00", "0:15"],
            "Check_Num": [1, 2, 3, 4, 5],
            "Return": [0, 0, 1, 0, 0],
            "Drive_Thru": [0, 0, 0, 0, 0],
            "Sub_Total": [10.0, 20.0, -5.0, 8.0, 4.0],
            "Tax": [0.8, 1.6, -0.4, 0.64, 0.32],
            "Discount_Type": ["", "SENIOR CITIZEN ", "", "", ""],
            "Discount_Amt": [0.0, 2.0, 0.0, 0.0, 0.0],
            "Total": [10.8, 19.6, -5.4, 8.64, 4.32],
        }
    )
    items = pd.DataFrame(
        {"Receipt_ID": ["a", "b"], "Inv_Num": [1, 2], "Price": [10.0, 20.0], "Food_Cost": [1, 1], "Count": [1, 1]}
        | {"Sales_Total": [10.0, 20.0], "Cost_Total": [1.0, 1.0]}
    )
    stores = pd.DataFrame({"Store_Name": ["s7", "s9"], "Store_Num": [7, 9], "Store_State": ["North State"] * 2})
    receipts.to_csv(tmp_path / "Receipt.csv", index=False, encoding="utf-8-sig")
    items.to_csv(tmp_path / "Item_on_receipt.csv", index=False, encoding="utf-8-sig")
    stores.to_csv(tmp_path / "SA1_AppWichStoreAttributes.csv", index=False)
    return tmp_path


def test_sandwich_net_sales_excludes_tax_and_subtracts_discounts(tmp_path):
    b = sandwich.load(_write_sandwich(tmp_path))
    d = b.daily.set_index(["branch_id", "date"])
    day = pd.Timestamp("2012-04-01")
    # store 7 on 1 Apr: 10 + (20 - 2) + (-5 return) = 23; orders exclude the return
    assert d.loc[("sandwich-7", day), "net_sales"] == pytest.approx(23.0)
    assert d.loc[("sandwich-7", day), "orders"] == 2
    assert d.loc[("sandwich-7", day), "aov"] == pytest.approx(11.5)


def test_sandwich_missing_day_stays_missing_not_zero(tmp_path):
    b = sandwich.load(_write_sandwich(tmp_path))
    rows = b.daily[(b.daily["branch_id"] == "sandwich-7")]
    assert pd.Timestamp("2012-04-02") not in set(rows["date"])  # no row: unknown, never a 0 row
    q = b.quality["branches"]["sandwich-7"]
    assert q["missing_days"] == 1 and q["days_with_data"] == 2


def test_sandwich_quality_reports_receipts_without_items_and_returns(tmp_path):
    q = sandwich.load(_write_sandwich(tmp_path)).quality
    assert q["receipts"] == 5 and q["returns"] == 1
    assert q["receipts_without_items"] == 3
    assert q["receipts_before_6am"] == 1


def test_sandwich_hourly_uses_receipt_start_time(tmp_path):
    h = sandwich.load(_write_sandwich(tmp_path)).hourly
    s7 = h[(h["branch_id"] == "sandwich-7") & (h["date"] == pd.Timestamp("2012-04-01"))].set_index("hour")
    assert s7.loc[12, "net_sales"] == pytest.approx(13.0) and s7.loc[7, "orders"] == 1


# ---------------------------------------------------------------- recruit loader
def _write_recruit(tmp_path):
    pd.DataFrame(
        {
            "air_store_id": ["air_1", "air_1", "air_1", "air_2"],
            "visit_date": ["2016-01-13", "2016-01-14", "2016-01-16", "2016-01-13"],
            "visitors": [25, 32, 0, 7],
        }
    ).to_csv(tmp_path / "air_visit_data.csv", index=False)
    pd.DataFrame(
        {"calendar_date": ["2016-01-11", "2016-01-13"], "day_of_week": ["Monday", "Wednesday"], "holiday_flg": [1, 0]}
    ).to_csv(tmp_path / "date_info.csv", index=False)
    pd.DataFrame(
        {"air_store_id": ["air_1", "air_2"], "air_genre_name": ["Cafe/Sweets"] * 2, "air_area_name": ["x", "y"]}
    ).to_csv(tmp_path / "air_store_info.csv", index=False)
    return tmp_path


def test_recruit_visitors_are_orders_and_money_is_unknown(tmp_path):
    b = recruit.load(_write_recruit(tmp_path))
    d = b.daily.set_index(["branch_id", "date"])
    assert d.loc[("recruit-air_1", pd.Timestamp("2016-01-14")), "orders"] == 32
    assert d["net_sales"].isna().all() and d["aov"].isna().all()  # unknown, never 0
    assert b.target_note == "visitors, not orders"


def test_recruit_holidays_come_from_date_info(tmp_path):
    assert recruit.load(_write_recruit(tmp_path)).holidays == [date(2016, 1, 11)]


def test_recruit_zero_visitor_row_is_reported(tmp_path):
    q = recruit.load(_write_recruit(tmp_path)).quality["branches"]["recruit-air_1"]
    assert q["zero_days"] == 1 and q["missing_days"] == 1


# ---------------------------------------------------------------- canonical schema
def _daily(n=3):
    dates = pd.date_range("2016-01-01", periods=n)
    return pd.DataFrame({"tenant": "t", "branch_id": "b", "date": dates, "net_sales": 10.0, "orders": 2.0, "aov": 5.0})


def test_validator_accepts_a_good_frame():
    common.validate_daily(_daily())


@pytest.mark.parametrize(
    "broken",
    [
        lambda d: d.drop(columns=["orders"]),
        lambda d: pd.concat([d, d.iloc[[0]]]),  # duplicate (tenant, branch, date)
        lambda d: d.assign(aov=99.0),  # aov must equal net_sales / orders
        lambda d: d.assign(orders=-1.0),
    ],
)
def test_validator_rejects_a_bad_frame(broken):
    with pytest.raises(common.BenchmarkDataError):
        common.validate_daily(broken(_daily()))


def test_aov_is_unknown_without_orders():
    d = common.with_aov(_daily().assign(orders=[2.0, 0.0, np.nan]))
    assert d["aov"].iloc[0] == 5.0 and d["aov"].iloc[1:].isna().all()


# ---------------------------------------------------------------- origins and splits
def test_development_origins_end_before_the_development_end():
    split = common.Split(dev_end=date(2012, 12, 31), test_start=date(2013, 1, 1), test_end=date(2013, 3, 24))
    origins = common.origins(date(2012, 4, 1), split, "dev")
    assert origins[-1] + timedelta(days=14) <= split.dev_end
    assert origins[0] >= date(2012, 4, 1) + timedelta(days=common.MIN_HISTORY_DAYS - 1)
    assert all((b - a).days == 7 for a, b in zip(origins, origins[1:], strict=False))


def test_test_origins_forecast_only_test_days():
    split = common.Split(dev_end=date(2012, 12, 31), test_start=date(2013, 1, 1), test_end=date(2013, 3, 24))
    origins = common.origins(date(2012, 4, 1), split, "test")
    assert origins[0] + timedelta(days=1) == split.test_start
    assert origins[-1] + timedelta(days=14) <= split.test_end


def test_store_samples_are_seeded_and_disjoint():
    stores = [f"s{i}" for i in range(50)]
    a, b = common.sample_pair(stores, 10, seed=7)
    assert a == common.sample_pair(stores, 10, seed=7)[0] and not set(a) & set(b) and len(b) == 10


def test_holiday_weeks_are_iso_weeks():
    weeks = common.holiday_weeks([date(2012, 11, 22)])  # Thanksgiving 2012: ISO week 47
    assert common.segment(date(2012, 11, 19), weeks) == "holiday_week"
    assert common.segment(date(2012, 11, 26), weeks) == "normal"


# ---------------------------------------------------------------- runner
def _series(days=140, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2016-01-01", periods=days)
    week = np.array([1.0, 0.9, 0.95, 1.0, 1.2, 1.5, 1.3])
    return pd.Series(1000 * week[idx.day_of_week] + rng.normal(0, 40, days), index=idx)


def test_runner_sees_nothing_after_the_origin():
    """Changing every value after the origin must not change a single published point."""
    s = _series()
    origin = date(2016, 4, 30)
    a = fb.evaluate_branch("b", s, origin)
    s2 = s.copy()
    s2[s2.index > pd.Timestamp(origin)] *= 7
    b = fb.evaluate_branch("b", s2, origin)
    assert a["rows"]["point"].tolist() == b["rows"]["point"].tolist()
    assert len(a["rows"]) == 14 and a["rows"]["date"].min() == pd.Timestamp(origin) + pd.Timedelta(days=1)


def test_runner_reports_seasonal_naive_and_the_best_baseline():
    s = _series()
    out = fb.evaluate_branch("b", s, date(2016, 4, 30))
    rows = out["rows"]
    # seasonal naive = the same weekday one week before the origin window
    first = rows.iloc[0]
    assert first["seasonal_naive"] == pytest.approx(s[first["date"] - pd.Timedelta(days=7)])
    assert out["branch"]["best_baseline"] is not None and rows["scale"].notna().all()


def test_scores_compare_served_and_seasonal_naive_on_the_same_rows():
    rows = pd.DataFrame(
        {
            "branch_id": ["b1", "b1", "b2", "b2"],
            "actual": [100.0, 100.0, 50.0, np.nan],  # a missing actual is not scored
            "point": [90.0, 110.0, 55.0, 1.0],
            "seasonal_naive": [80.0, 120.0, 40.0, 1.0],
            "best_baseline_point": [90.0, 110.0, 45.0, 1.0],
            "scale": [10.0, 10.0, 5.0, 5.0],
            "lower": [85.0, np.nan, 50.0, np.nan],
            "upper": [95.0, np.nan, 60.0, np.nan],
        }
    )
    m = fb.metrics(rows)
    assert m["n"] == 3
    assert m["mase"] == pytest.approx((1 + 1 + 1) / 3)
    assert m["mase_seasonal_naive"] == pytest.approx((2 + 2 + 2) / 3)
    assert m["relative_mase"] == pytest.approx(0.5)
    assert m["coverage"] == pytest.approx(0.5)  # 2 rows with an interval: 1 inside


def test_report_labels_every_number():
    text = fb.render_table(pd.DataFrame({"a": [1.0]}))
    assert LABEL in text


# ---------------------------------------------------------------- real data (local only)
needs_sandwich = pytest.mark.skipif(not sandwich.available(), reason=common.SKIP_REASON)
needs_recruit = pytest.mark.skipif(not recruit.available(), reason=common.SKIP_REASON)


@needs_sandwich
def test_real_sandwich_loads_ten_stores():
    b = sandwich.load()
    assert b.daily["branch_id"].nunique() == 10
    common.validate_daily(b.daily)


@needs_recruit
def test_real_recruit_loads_829_stores():
    b = recruit.load()
    assert b.daily["branch_id"].nunique() == 829
    common.validate_daily(b.daily)


def _toy_cfg(**over):
    cfg = {"dataset": "toy", "part": "dev", "target": "net_sales", "target_note": "toy", "stores": ["b"]}
    cfg |= {"sample": None, "engine_version": "0.7.1", "engine_config_hash": "aaaa", "wall_s": 1.0}
    return cfg | over


def _write_config(d, **cfg):
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text(json.dumps(cfg))


def _write_toy_run(d, rows, branches, cfg=None):
    """A saved results folder: rows, branches and config.json (the toy config unless `cfg` is given)."""
    d.mkdir(parents=True, exist_ok=True)
    rows.to_parquet(d / "rows.parquet")
    branches.to_parquet(d / "branches.parquet")
    _write_config(d, **(cfg or _toy_cfg()))


def _blank_subtotal(d, receipt_id):
    """Make one receipt's Sub_Total unknown (NaN) in the sandwich files under `d`."""
    r = pd.read_csv(d / "Receipt.csv", encoding="utf-8-sig")
    r.loc[r["Receipt_ID"] == receipt_id, "Sub_Total"] = np.nan
    r.to_csv(d / "Receipt.csv", index=False, encoding="utf-8-sig")


def test_report_is_rebuilt_from_saved_results(tmp_path, monkeypatch):
    """The report needs only saved rows, branches and config: no recompute, every table labelled."""
    s = _series()
    out = fb.evaluate_branch("b", s, date(2016, 4, 30))
    rows = out["rows"].assign(actual=out["rows"]["date"].map(s), segment="normal")
    res = tmp_path / "results" / "toy_dev_net_sales"
    _write_toy_run(res, rows, pd.DataFrame([out["branch"]]), _toy_cfg(engine_config_hash="abc123def4567"))
    daily = pd.DataFrame({"tenant": "t", "branch_id": "b", "date": s.index, "net_sales": s.to_numpy()})
    daily = common.with_aov(daily.assign(orders=10.0))
    quality = {"receipts": 1, "branches": common.quality_report(daily, "net_sales")}
    (res / "quality.json").write_text(json.dumps(quality))
    monkeypatch.setattr(fb, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(fb, "REPORT", tmp_path / "report.md")
    text = fb.report()
    assert (tmp_path / "report.md").read_text() == text
    assert text.count(LABEL) >= 6 and "Toy: dev" in text and "beats seasonal naive" in text


def test_every_store_shares_one_origin_grid():
    split = recruit.SPLIT
    a = common.origins(date(2016, 1, 1), split, "dev")
    b = common.origins(date(2016, 3, 9), split, "dev")
    assert set(b) <= set(a) and a[-1] == b[-1] == split.dev_end - timedelta(days=14)


# ---------------------------------------------------------------- code review fixes (step 1)
def test_recruit_flagged_weekend_holidays_count(tmp_path):
    """date_info.csv flags only real holidays on weekends (9 of 148 weekend days, e.g. Showa Day 2017-04-29)."""
    d = _write_recruit(tmp_path)
    pd.DataFrame(
        {
            "calendar_date": ["2016-01-11", "2016-01-16", "2016-01-13"],
            "day_of_week": ["Monday", "Saturday", "Wednesday"],
        }
        | {"holiday_flg": [1, 1, 0]}
    ).to_csv(d / "date_info.csv", index=False)
    assert recruit.load(d).holidays == [date(2016, 1, 11), date(2016, 1, 16)]


def test_rows_are_the_14_days_after_the_origin_even_when_the_cutoff_is_earlier():
    """Origin day missing: the engine forecasts from the day after its cutoff; only origin+1 .. origin+14 count."""
    s = _series()
    origin = date(2016, 4, 30)
    s = s.drop(pd.Timestamp(origin))  # the origin day has no data
    rows = fb.evaluate_branch("b", s, origin)["rows"]
    assert rows["date"].min() > pd.Timestamp(origin)
    assert rows["date"].max() <= pd.Timestamp(origin) + pd.Timedelta(days=14)
    assert (rows["horizon"] == (rows["date"] - pd.Timestamp(origin)).dt.days).all()


def test_a_failing_task_is_recorded_not_fatal_and_no_points_gives_an_empty_frame():
    out = fb._worker(("b", pd.Series(dtype=float), date(2016, 4, 30)))  # no data at all
    assert out["rows"].empty and out["branch"]["status"].startswith("error")
    rows, branches = fb.combine([out])
    assert rows.empty and list(rows.columns) == fb.ROW_COLUMNS and len(branches) == 1


def test_results_are_kept_per_engine_version(monkeypatch, tmp_path):
    monkeypatch.setattr(fb, "RESULTS", tmp_path)
    a = fb.result_dir("sandwich", "dev", "net_sales", "0.7.1-aaaa")
    b = fb.result_dir("sandwich", "dev", "net_sales", "0.8.0-bbbb")
    assert a != b and "0.7.1-aaaa" in a.name


def test_sandwich_unknown_money_stays_unknown(tmp_path):
    d = _write_sandwich(tmp_path)
    _blank_subtotal(d, "e")  # store 7's only receipt on 3 Apr
    b = sandwich.load(d)
    day = b.daily.set_index(["branch_id", "date"]).loc[("sandwich-7", pd.Timestamp("2012-04-03"))]
    assert np.isnan(day["net_sales"]) and np.isnan(day["aov"]) and day["orders"] == 1
    assert b.quality["receipts_missing_money"] == 1


def test_validator_rejects_a_made_up_aov_where_it_must_be_unknown():
    with pytest.raises(common.BenchmarkDataError):
        common.validate_daily(_daily().assign(orders=0.0, aov=-1.0))


# ---------------------------------------------------------------- second review pass (step 1)
def test_sandwich_hourly_unknown_money_stays_unknown(tmp_path):
    d = _write_sandwich(tmp_path)
    _blank_subtotal(d, "b")  # one of two receipts in store 7's 12:00 hour
    h = sandwich.load(d).hourly
    s7 = h[(h["branch_id"] == "sandwich-7") & (h["date"] == pd.Timestamp("2012-04-01"))].set_index("hour")
    assert np.isnan(s7.loc[12, "net_sales"]) and s7.loc[7, "net_sales"] == pytest.approx(10.0)


def test_failed_store_origins_are_counted_and_an_all_failed_run_renders(tmp_path):
    res = tmp_path / "toy_dev_net_sales_0.7.1-aaaa"
    rows, branches = fb.combine([fb._worker(("b", pd.Series(dtype=float), date(2016, 4, 30)))])
    _write_toy_run(res, rows.assign(actual=np.nan, segment="normal"), branches)
    text = fb.dataset_section(res, fb._config(res))
    assert "1 of 1 store-origins failed" in text and LABEL in text


def test_results_appear_only_when_complete(monkeypatch, tmp_path):
    """A run that dies while writing leaves no results folder (so it cannot lock the test window)."""
    out = tmp_path / "x_dev_net_sales_k"

    def boom(self, path):
        raise OSError("disk full")

    frame = pd.DataFrame({"a": [1]})
    monkeypatch.setattr(pd.DataFrame, "to_parquet", boom)
    with pytest.raises(OSError):
        fb.write_results(out, frame, frame, {}, {})
    assert not out.exists()


# ------------------------------------------------- third review pass (step 1): frozen samples, test guard
def _dev_run(results, name, key, stores):
    _write_config(results / f"{name}_dev_x_{key}", dataset=name, part="dev", stores=stores)


def test_sample_sizes_are_fixed_in_code():
    assert fb.SAMPLES == {"sandwich": None, "recruit": 200}


def test_test_stores_never_overlap_a_development_run(monkeypatch, tmp_path):
    monkeypatch.setattr(fb, "RESULTS", tmp_path)
    with pytest.raises(SystemExit, match="no development run"):
        fb.check_test_stores("recruit", ["c"])
    _dev_run(tmp_path, "recruit", "0.7.1-aaaa", ["a", "b"])
    _dev_run(tmp_path, "recruit", "1.0.0-cccc", ["a", "d"])
    fb.check_test_stores("recruit", ["c", "e"])
    with pytest.raises(SystemExit, match="overlap"):
        fb.check_test_stores("recruit", ["c", "d"])  # d was developed on by a later engine


def test_test_run_needs_final():
    with pytest.raises(SystemExit, match="--final"):
        fb.run("sandwich", "test", 1, final=False)


def test_report_renders_when_no_row_can_be_scored(tmp_path):
    s = _series()
    out = fb.evaluate_branch("b", s, date(2016, 4, 30))
    res = tmp_path / "toy_dev_net_sales_0.7.1-aaaa"
    _write_toy_run(res, out["rows"].assign(actual=np.nan, segment="normal"), pd.DataFrame([out["branch"]]))
    assert "on 0 of 1 stores" in fb.dataset_section(res, fb._config(res))


# ------------------------------------------------- fourth review pass (step 1)
def test_sandwich_test_reuses_its_stores_because_it_is_a_time_split(monkeypatch, tmp_path):
    monkeypatch.setattr(fb, "RESULTS", tmp_path)
    _dev_run(tmp_path, "sandwich", "0.7.1-aaaa", ["s1", "s2"])
    fb.check_test_stores("sandwich", ["s1", "s2"])  # not sampled: same stores, later dates


def test_a_dev_run_without_its_store_list_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(fb, "RESULTS", tmp_path)
    _write_config(tmp_path / "recruit_dev_orders_0.7.1-aaaa", dataset="recruit", part="dev")
    with pytest.raises(SystemExit, match="store list"):
        fb.check_test_stores("recruit", ["c"])


# ------------------------------------------------- fifth review pass (step 1): the test-window freeze file
def _freeze(tmp_path, monkeypatch, before="0.7.1-aaaa", after="1.0.0-cccc"):
    f = tmp_path / "freeze.json"
    f.write_text(json.dumps({"before": before, "after": after}))
    monkeypatch.setattr(fb, "FREEZE", f)
    monkeypatch.setattr(fb, "RESULTS", tmp_path / "results")
    (tmp_path / "results").mkdir()
    return tmp_path / "results"


def test_only_the_frozen_keys_may_run_the_test_window(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="not in the test freeze"):
        fb.guard_test_window("sandwich", "0.7.1-bbbb")  # a tweaked config of the same version
    fb.guard_test_window("sandwich", "0.7.1-aaaa")
    (res / "sandwich_test_net_sales_0.7.1-aaaa").mkdir()
    with pytest.raises(SystemExit, match="already been run"):
        fb.guard_test_window("sandwich", "0.7.1-aaaa")


def test_the_after_key_needs_a_development_run_on_every_dataset_and_the_before_run(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch, after="1.0.0-cccc")
    with pytest.raises(SystemExit, match="before"):
        fb.guard_test_window("sandwich", "1.0.0-cccc")  # the before run comes first
    (res / "sandwich_test_net_sales_0.7.1-aaaa").mkdir()
    _dev_run(res, "sandwich", "1.0.0-cccc", ["s1"])
    with pytest.raises(SystemExit, match="development run on every dataset"):
        fb.guard_test_window("sandwich", "1.0.0-cccc")  # recruit has no 1.0.0-cccc development run
    _dev_run(res, "recruit", "1.0.0-cccc", ["a"])
    fb.guard_test_window("sandwich", "1.0.0-cccc")


def test_partial_folders_never_count(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch)
    _write_config(res / "sandwich_test_net_sales_0.7.1-aaaa.partial", dataset="sandwich")
    fb.guard_test_window("sandwich", "0.7.1-aaaa")  # a killed run did not use the slot
    assert fb.result_dirs("*") == []


def test_final_is_refused_on_a_development_run():
    with pytest.raises(SystemExit, match="--part test"):
        fb.run("sandwich", "dev", 1, final=True)


def test_sandwich_store_list_is_not_needed_for_its_time_split(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch)
    _write_config(res / "sandwich_dev_net_sales_0.7.1-aaaa", dataset="sandwich", part="dev")
    fb.check_test_stores("sandwich", ["s1"])


def test_the_committed_freeze_names_the_v071_baseline():
    freeze = json.loads(fb.FREEZE.read_text())
    assert freeze["before"] == "0.7.1-02aaef1f-" + V071_SOURCE  # pinned: never follows the live engine
    assert freeze.get("after") != freeze["before"]


# ------------------------------------------------- sixth review pass (step 1)
def test_no_test_run_before_the_step_12_freeze(monkeypatch, tmp_path):
    _freeze(tmp_path, monkeypatch, after=None)
    with pytest.raises(SystemExit, match="step 12 freeze"):
        fb.guard_test_window("sandwich", "0.7.1-aaaa")


def test_at_most_two_test_runs_per_dataset_whatever_the_freeze_says(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch, after="1.0.1-dddd")
    (res / "sandwich_test_net_sales_0.7.1-aaaa").mkdir()
    (res / "sandwich_test_net_sales_1.0.0-cccc").mkdir()  # both slots used; then someone edits `after`
    with pytest.raises(SystemExit, match="at most twice"):
        fb.guard_test_window("sandwich", "1.0.1-dddd")


def test_a_test_slot_is_claimed_atomically(monkeypatch, tmp_path):
    _freeze(tmp_path, monkeypatch)
    fb.claim_test_slot("sandwich", "0.7.1-aaaa")
    with pytest.raises(SystemExit, match="already been run or is running"):
        fb.guard_test_window("sandwich", "0.7.1-aaaa")
    with pytest.raises(SystemExit, match="already been run or is running"):
        fb.claim_test_slot("sandwich", "0.7.1-aaaa")


# ------------------------------------------------- seventh review pass (step 1)


def test_the_source_fingerprint_follows_tracked_engine_files_not_libraries(monkeypatch, tmp_path):
    files = []
    for rel in ("engines/forecast/a.py", "engines/forecast/sub/b.py", "contracts/data.py"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x = 1\n")
        files.append(f)
    monkeypatch.setattr(fb.common, "ROOT", tmp_path)
    monkeypatch.setattr(fb, "tracked_engine_files", lambda: files)
    h = fb.engine_source_sha256()
    files[1].write_text("x = 2\n")  # a nested engine file counts
    assert fb.engine_source_sha256() != h


def test_the_engine_key_is_version_config_hash_and_source_fingerprint():
    key = fb.engine_key()
    assert key.count("-") == 2
    assert fb.engine_key("f" * 64).endswith("-ffffffff") and fb.engine_key("f" * 64) != key


def test_engine_import_closure_is_fingerprinted():
    names = {str(f.relative_to(fb.common.ROOT)) for f in fb.tracked_engine_files()}
    for must in ("engines/forecast/engine.py", "engines/base.py", "contracts/results.py", "contracts/data.py"):
        assert must in names
    assert "data/snapshot.py" in names and "contracts/common.py" in names
    assert not any(n.startswith("eval/") for n in names)  # the harness is not the engine


def test_a_test_run_refuses_uncommitted_engine_files(monkeypatch):
    monkeypatch.setattr(fb, "dirty_engine_files", lambda: ["engines/forecast/models.py"])
    with pytest.raises(SystemExit, match="uncommitted"):
        fb.run("sandwich", "test", 1, final=True)


def test_results_are_refused_if_the_engine_changed_during_the_run():
    with pytest.raises(SystemExit, match="changed during the run"):
        fb.check_source_unchanged("a" * 64, "b" * 64)


def test_the_after_run_needs_a_finished_before_result_not_a_claim(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch)
    _dev_run(res, "sandwich", "1.0.0-cccc", ["s1"])
    _dev_run(res, "recruit", "1.0.0-cccc", ["a"])
    fb.claim_test_slot("sandwich", "0.7.1-aaaa")  # the before run started (or died) but never finished
    with pytest.raises(SystemExit, match="before"):
        fb.guard_test_window("sandwich", "1.0.0-cccc")


def test_a_run_that_fails_before_writing_results_releases_its_claim(monkeypatch, tmp_path):
    _freeze(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError):
        with fb.test_slot("sandwich", "0.7.1-aaaa"):
            raise RuntimeError("worker pool failed")
    fb.guard_test_window("sandwich", "0.7.1-aaaa")  # nothing was seen: the slot is free again


def test_claims_are_recounted_so_concurrent_runs_cannot_exceed_two(monkeypatch, tmp_path):
    res = _freeze(tmp_path, monkeypatch, after="1.0.1-dddd")
    (res / ".claim-sandwich-0.7.1-aaaa").write_text("t")
    (res / ".claim-sandwich-9.9.9-zzzz").write_text("t")  # another run claimed between guard and claim
    with pytest.raises(SystemExit, match="at most twice"):
        fb.claim_test_slot("sandwich", "1.0.1-dddd")
    assert not (res / ".claim-sandwich-1.0.1-dddd").exists()


# ------------------------------------------------- ninth review pass (step 1)
def test_a_test_run_refuses_other_library_versions_than_its_development_run(monkeypatch, tmp_path):
    monkeypatch.setattr(fb, "RESULTS", tmp_path)
    _write_config(
        tmp_path / "sandwich_dev_net_sales_0.7.1-aaaa", libraries={"statsmodels": "0.15.0", "lightgbm": "4.7.0"}
    )
    fb.check_libraries("sandwich", "0.7.1-aaaa", {"statsmodels": "0.15.0", "lightgbm": "4.7.0"})
    with pytest.raises(SystemExit, match="library versions differ"):
        fb.check_libraries("sandwich", "0.7.1-aaaa", {"statsmodels": "0.16.0", "lightgbm": "4.7.0"})
    with pytest.raises(SystemExit, match="not installed"):
        fb.check_libraries("sandwich", "0.7.1-aaaa", {"statsmodels": "not installed", "lightgbm": "4.7.0"})


def test_external_dir_can_be_shared_by_a_worktree(monkeypatch, tmp_path):
    import importlib

    monkeypatch.setenv("BE_EXTERNAL_DIR", str(tmp_path))
    from eval.benchmarks import common as c

    c2 = importlib.reload(c)
    try:
        assert c2.EXTERNAL == tmp_path
    finally:
        monkeypatch.delenv("BE_EXTERNAL_DIR")
        importlib.reload(c)


def test_untracked_engine_files_count_in_the_fingerprint(monkeypatch):
    calls = []
    monkeypatch.setattr(fb, "_git", lambda *a: calls.append(a) or "")
    fb.tracked_engine_files()
    assert any("--others" in a for a in calls)  # untracked, non-ignored files are hashed too


def test_outside_git_the_error_is_clear(monkeypatch):
    def fail(*a, **k):
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(SystemExit, match="git checkout"):
        fb.tracked_engine_files()


# ------------------------------------------------- full review after step 2
def test_only_days_the_engine_would_score_are_scored():
    """A 0 or negative actual (no confirmation it is a genuine zero) is not scored, as the engine's own backtest."""
    rows = pd.DataFrame(
        {"branch_id": ["b", "b", "b"], "date": pd.to_datetime(["2016-01-04", "2016-01-05", "2016-01-06"])}
    )
    daily = pd.DataFrame(
        {"tenant": "t", "branch_id": "b", "date": rows["date"], "net_sales": [100.0, 0.0, -5.0], "orders": 1.0}
    )
    b = common.Benchmark("x", common.with_aov(daily), None, [], sandwich.SPLIT, {})
    out = fb.attach_actuals(rows, b, "net_sales")
    assert out["actual"].tolist()[0] == 100.0 and out["actual"].iloc[1:].isna().all()


def test_a_failing_baseline_refit_does_not_lose_the_engines_forecast(monkeypatch):
    from engines.forecast import models
    from engines.forecast.baselines import ModelError

    def boom(*a, **k):
        raise ModelError("no recent same-weekday values")

    out0 = fb.evaluate_branch("b", _series(), date(2016, 4, 30))
    best = out0["branch"]["best_baseline"]
    assert best != "seasonal_naive"  # otherwise this test would not exercise the refit
    real = models.CANDIDATES[best]
    monkeypatch.setitem(models.CANDIDATES, best, models.ForecastModel(real.name, boom, real.kind))
    out = fb.evaluate_branch("b", _series(), date(2016, 4, 30))
    assert len(out["rows"]) == 14 and out["rows"]["best_baseline_point"].notna().all()


def test_orders_x_aov_pool_is_fitted_once_per_origin_and_reaches_the_workers(monkeypatch):
    """Step 5a: with the switch on, the worker initializer adds the orders x AOV pool with the orders fits made
    first, and _fit_origin fits the pool of the named candidate only."""
    pytest.importorskip("lightgbm")
    from engines.forecast import decompose
    from tests.test_forecast_decompose import _pool

    pool, orders, sales = _pool(n=4, end="2024-03-31")
    monkeypatch.setattr(decompose, "ENABLED", True)
    monkeypatch.setattr(fb, "_POOLS", [])  # restored after the test, whatever happens
    origin = pd.Timestamp("2024-03-01")
    fb._set_pool(sales, pool.metas, orders=orders)
    fits = fb._fit_origin(origin, kind=decompose.NAME)
    assert fits and all(k[0] == origin for k in fits)
    fb._set_pool(sales, pool.metas, orders=orders, orders_fits=fits)
    worker = next(p for p in fb._POOLS if p.name == decompose.NAME)
    assert worker.fitted().keys() >= fits.keys()
    out = worker.model_for("b1", until=origin).forecast(sales["b1"]["value"], [], origin, 14)
    assert len(out) == 14 and (out["point"] > 0).all()


def test_weather_reaches_the_pool_metas_only_when_the_switch_is_on(monkeypatch):
    """BE_FORECAST_WEATHER: pool_inputs gives each store its daily weather; off, no weather is loaded at all."""
    from dataclasses import replace

    from engines.forecast import pooled

    daily = pd.DataFrame(
        {"tenant": "t", "branch_id": "sandwich-2", "date": pd.date_range("2012-04-01", periods=60), "net_sales": 100.0,
         "orders": 10.0}
    )  # fmt: skip
    b = common.Benchmark("sandwich", common.with_aov(daily), None, [], sandwich.SPLIT, {})
    monkeypatch.setattr(fb, "benchmark", lambda name: b)
    w = pd.DataFrame({"temp_max": 70.0, "precip": 0.0, "wet_hours": 0.0}, index=daily["date"])
    loaded: list[str] = []
    monkeypatch.setattr(fb, "store_weather", lambda name: loaded.append(name) or {"sandwich-2": w})
    series = {"sandwich-2": daily.set_index("date")["net_sales"]}
    until = pd.Timestamp("2012-05-30")

    monkeypatch.setattr(pooled, "OPTIONS", replace(pooled.OPTIONS, weather=False))
    _, metas = fb.pool_inputs("sandwich", series, ["sandwich-2"], until)
    assert metas["sandwich-2"].weather is None and not loaded

    monkeypatch.setattr(pooled, "OPTIONS", replace(pooled.OPTIONS, weather=True))
    _, metas = fb.pool_inputs("sandwich", series, ["sandwich-2"], until)
    assert metas["sandwich-2"].weather is w and loaded == ["sandwich"]


def test_a_dataset_without_weather_says_so(capsys):
    fb.store_weather.cache_clear()
    assert fb.store_weather("recruit") == {}
    assert "recruit has no weather" in capsys.readouterr().out


def test_the_harness_drives_an_older_engine_api():
    """Step 12: the frozen `before` run uses v0.7.1's engine with the final harness: arguments and fields that engine
    does not have are left out, and a module it lacks counts as switched off."""
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class OldMeta:
        source_id: str | None = None

    def old_forecast_branch(ctx, branch_id, meta):
        return ctx, branch_id, meta

    assert fb._supported(OldMeta, country="US", holidays=()) == OldMeta()
    assert fb._supported_kwargs(old_forecast_branch, pools=[], pool_until=None) == {}
    assert fb._optional_module("no_such_module_in_v071").ENABLED is False
    assert fb._optional_module("pooled").NAME == "pooled_lightgbm"


# ------------------------------------------------- pre-launch hardening, Task 2b: the foundation cache key
def test_the_foundation_cache_key_keeps_old_files_and_separates_cross_learning(monkeypatch):
    """Default settings give the key the cache files were written under (so they stay valid); cross_learning off or
    another Chronos batch size gets its own key, so an off run never reads the on forecasts."""
    from engines.forecast import foundation

    frames = {"s1": pd.DataFrame({"value": [1.0, 2.0, 3.0]}, index=pd.date_range("2024-01-01", periods=3))}
    default = fb.foundation_cache_key(frames)
    assert default == "ece55d5c41b5978e"  # computed with the key formula used before this change
    monkeypatch.setattr(foundation, "CROSS_LEARNING", False)
    off = fb.foundation_cache_key(frames)
    monkeypatch.setattr(foundation, "CROSS_LEARNING", True)
    monkeypatch.setattr(foundation, "CHRONOS_BATCH_SIZE", 64)
    assert len({default, off, fb.foundation_cache_key(frames)}) == 3
