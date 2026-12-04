"""Unit tests for the planning pipeline steps, maintenance windows, OEE efficiency, and debouncer (no DB)."""
import datetime as dt
import threading
import time

import pandas as pd

from app.engines.planning import (
    apply_maintenance_to_buckets,
    build_buckets,
    build_exceptions,
    compute_adherence,
    compute_readiness_status,
    compute_rough_cut_weeks,
    resolve_line_efficiency,
)
from app.services.pipeline_service import DebouncedTrigger
from app.services.settings_service import DEFAULTS


def test_readiness_status_logic():
    now = dt.datetime(2026, 12, 4, 12, 0, 0)
    st, age = compute_readiness_status(False, True, 0, None, 48, now=now)
    assert st == "MISSING" and age is None

    st, age = compute_readiness_status(False, False, 0, None, 48, now=now)
    assert st == "OPTIONAL_MISSING" and age is None

    st, age = compute_readiness_status(True, True, 50, dt.datetime(2026, 12, 4, 0, 0, 0), 48, now=now)
    assert st == "READY" and age == 12.0

    st, age = compute_readiness_status(True, True, 50, dt.datetime(2026, 12, 1, 0, 0, 0), 48, now=now)
    assert st == "STALE" and age == 84.0


def test_maintenance_windows_reduce_bucket_capacity():
    cfg = DEFAULTS["planning"]
    # 2026-08-03 is Monday; 3 shifts (06-14, 14-22, 22-06), 450 net mins each
    buckets = build_buckets(dt.date(2026, 8, 3), 1, cfg, pd.DataFrame())
    maint = pd.DataFrame([
        {
            "line_id": "L1",
            "start_ts": pd.Timestamp("2026-08-03T08:00:00"),
            "end_ts": pd.Timestamp("2026-08-03T10:00:00"),
            "status": "PLANNED",
        },
        {
            "line_id": "L1",
            "start_ts": pd.Timestamp("2026-08-03T15:00:00"),
            "end_ts": pd.Timestamp("2026-08-03T17:00:00"),
            "status": "CANCELLED",
        },
    ])
    cap_min, summary = apply_maintenance_to_buckets(buckets, ["L1", "L2"], maint, {"L1": 0.8, "L2": 0.8})
    # Shift A on L1 had 450 * 0.8 = 360 min; 120 min window * 0.8 = 96 min removed -> 264 min
    assert cap_min["L1"][0] == 264.0
    # Cancelled window on Shift B does not reduce capacity
    assert cap_min["L1"][1] == 360.0
    # Unrelated line L2 untouched
    assert cap_min["L2"][0] == 360.0
    assert summary == [{"line_id": "L1", "windows": 1, "capacity_removed_min": 96.0}]


def test_oee_efficiency_bounds_and_fallback():
    cfg = {**DEFAULTS["planning"], "efficiency_source": "oee", "efficiency_pct": 85}
    oee_map = {"L1": 25.0, "L2": 99.0, "L3": 78.4}
    frac, pct_map = resolve_line_efficiency(["L1", "L2", "L3", "L4"], cfg, oee_by_line=oee_map)
    assert pct_map == {"L1": 40.0, "L2": 95.0, "L3": 78.4, "L4": 85.0}
    assert frac["L1"] == 0.40 and frac["L2"] == 0.95

    # Fixed mode ignores oee_map
    fixed_cfg = {**cfg, "efficiency_source": "fixed"}
    _, fixed_pct = resolve_line_efficiency(["L1", "L3"], fixed_cfg, oee_by_line=oee_map)
    assert fixed_pct == {"L1": 85.0, "L3": 85.0}


def test_rough_cut_week_bucketing_and_overload():
    cfg = DEFAULTS["planning"]
    buckets = build_buckets(dt.date(2026, 8, 3), 2, cfg, pd.DataFrame())  # 2026-W32
    lines = pd.DataFrame([
        {"line_id": "L1", "stage_key": "ASSEMBLY", "plant_id": "P1", "capacity_per_hour": 60.0},
    ])
    line_rows = lines.set_index("line_id", drop=False).to_dict("index")
    cap_min = {"L1": [b.minutes * 1.0 for b in buckets]}  # 6 * 450 = 2700 min = 45 hours
    orders = pd.DataFrame([
        {"order_id": "O1", "product_id": "P", "quantity": 3000.0, "due_date": pd.Timestamp("2026-08-04"), "plant_id": "P1"},
    ])
    weekly, details = compute_rough_cut_weeks(orders, buckets, lines, line_rows, {}, {}, {}, {}, cfg, cap_min)
    assert len(weekly) == 1
    assert weekly[0]["week"] == "2026-W32"
    assert weekly[0]["required_hours"] == 50.0
    assert weekly[0]["available_hours"] == 45.0
    assert weekly[0]["overloaded"] is True
    assert details[0]["load_pct"] > 100.0


def test_debounce_collapses_three_events_into_one_run():
    calls = []
    done = threading.Event()

    def on_fire(src):
        calls.append(src)
        done.set()

    d = DebouncedTrigger(on_fire)
    d.trigger("inventory", 0.08)
    time.sleep(0.02)
    d.trigger("workforce", 0.08)
    time.sleep(0.02)
    d.trigger("supply_chain", 0.08)
    assert done.wait(timeout=1.5)
    time.sleep(0.05)
    assert calls == ["supply_chain"]


def test_exceptions_and_adherence():
    ex = build_exceptions(
        [{"order_id": "O1", "product_id": "P1", "quantity": 100, "late_days": 9, "late_reason": "Material", "gating_materials": ["M1"], "status": "SCHEDULED"}],
        [{"material_id": "M1", "required_qty": 100, "available_at_start": 10, "incoming_qty": 0, "short_qty": 90}],
        [{"week": "2026-W32", "line_id": "L1", "load_pct": 125.0, "required_hours": 50, "available_hours": 40, "overloaded": True}],
        {"by_shift": [{"date": "2026-08-03", "shift_id": "A", "headcount_required": 12, "headcount_available": 8, "gap": -4}]},
        [],
    )
    assert len(ex) == 4
    assert {e["owner_team"] for e in ex} == {"supply_chain", "planning", "workforce"}

    rows, summ = compute_adherence(
        [{"date": "2026-08-03", "line_id": "L1", "qty": 100.0}],
        pd.DataFrame([{"date": pd.Timestamp("2026-08-03"), "line_id": "L1", "actual_qty": 90.0}]),
    )
    assert summ["waiting"] is False
    assert summ["overall_adherence_pct"] == 90.0
    assert rows[0]["adherence_pct"] == 90.0
