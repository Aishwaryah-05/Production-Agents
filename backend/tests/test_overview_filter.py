"""Unit tests for the overview plan filter (no database needed)."""
from app.services.overview_service import filter_plan

PLAN = {
    "kpis": {"horizon_start": "2026-10-01", "horizon_end": "2026-10-31"},
    "orders": [
        {"order_id": "O1", "status": "SCHEDULED", "on_time": True, "late_days": 0, "quantity": 10, "due_date": "2026-10-05"},
        {"order_id": "O2", "status": "SCHEDULED", "on_time": False, "late_days": 3, "quantity": 20, "due_date": "2026-10-20",
         "late_reason": "Material"},
        {"order_id": "O3", "status": "WAITING_MATERIAL", "on_time": False, "late_days": 0, "quantity": 5, "due_date": "2026-10-25"},
    ],
    "schedule": [
        {"order_id": "O1", "line_id": "L1", "shift_id": "A", "date": "2026-10-03"},
        {"order_id": "O2", "line_id": "L2", "shift_id": "B", "date": "2026-10-18"},
        {"order_id": "O2", "line_id": "L1", "shift_id": "B", "date": "2026-10-19"},
    ],
    "line_utilization": [{"line_id": "L1", "utilization_pct": 40.0}, {"line_id": "L2", "utilization_pct": 60.0}],
    "daily_utilization": [
        {"line_id": "L1", "date": "2026-10-03", "used_min": 100, "capacity_min": 400},
        {"line_id": "L1", "date": "2026-10-19", "used_min": 300, "capacity_min": 400},
        {"line_id": "L2", "date": "2026-10-18", "used_min": 200, "capacity_min": 400},
    ],
    "recommendations": [{"title": "x"}],
}


def test_no_filter_keeps_plan_figures():
    out = filter_plan(PLAN, None, None, None, None)
    k = out["kpis"]
    assert (k["orders_total"], k["orders_scheduled"], k["orders_on_time"], k["orders_late"]) == (3, 2, 1, 1)
    assert k["orders_waiting_material"] == 1 and k["orders_unscheduled"] == 1
    assert k["bottleneck_line"] == "L2" and out["recommendations"] and not out["filtered"]


def test_line_and_shift_select_orders_by_schedule_slots():
    out = filter_plan(PLAN, None, None, "L1", "B")
    assert out["kpis"]["orders_total"] == 1 and out["kpis"]["orders_late"] == 1
    assert [u["line_id"] for u in out["line_utilization"]] == ["L1"] and out["filtered"]


def test_dates_select_orders_running_or_due_and_daily_load():
    out = filter_plan(PLAN, "2026-10-15", "2026-10-31", None, None)
    assert out["kpis"]["orders_total"] == 2           # O2 runs 18-19 Oct, O3 is due 25 Oct
    assert filter_plan(PLAN, "2026-10-01", "2026-10-03", None, None)["kpis"]["orders_total"] == 1   # O1 runs 3 Oct
    util = {u["line_id"]: u["utilization_pct"] for u in out["line_utilization"]}
    assert util == {"L1": 75.0, "L2": 50.0}           # only 18-19 Oct rows
    assert out["recommendations"] == []
