"""Unit tests for the data cache filter, cycle JSON sanitising and report generation (no database needed)."""
import datetime as dt
import io
import math

import numpy as np
import pandas as pd
from openpyxl import load_workbook

from app.data import repository
from app.services import report_service
from app.services.cycle_service import _clean


def test_filter_dates_matches_sql_semantics():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-10-01", "2026-10-02 13:00", "2026-10-03", None], format="mixed"),
                       "line_id": ["A", "B", "C", "D"], "actual_qty": [1, 2, 3, 4]})
    out = repository._filter_dates("production_actuals", df, dt.date(2026, 10, 2), dt.date(2026, 10, 3))
    # CAST(col AS DATE) BETWEEN from AND to: the 13:00 timestamp on the 2nd is included, NULL dates are dropped
    assert list(out["line_id"]) == ["B", "C"]


def test_filter_dates_without_bounds_returns_everything():
    df = pd.DataFrame({"date": pd.to_datetime(["2026-10-01"]), "line_id": ["A"], "actual_qty": [1]})
    assert repository._filter_dates("production_actuals", df, None, None) is df


def test_invalidate_drops_cached_frames():
    repository._frames["lines"] = (0.0, pd.DataFrame({"line_id": ["A"]}))
    repository.invalidate("lines")
    assert "lines" not in repository._frames


def test_clean_makes_engine_output_json_safe():
    raw = {"a": np.int64(3), "b": np.float64("nan"), "c": [math.inf, 1.5], "d": dt.date(2026, 1, 2),
           "e": pd.Timestamp("2026-01-02 03:04"), 5: {"nested": np.bool_(True)}}
    out = _clean(raw)
    assert out == {"a": 3, "b": None, "c": [None, 1.5], "d": "2026-01-02", "e": "2026-01-02T03:04:00",
                   "5": {"nested": True}}


def _run() -> dict:
    step = lambda key, title, data, metrics=None: {  # noqa: E731
        "key": key, "title": title, "agent": "planning", "status": "DONE", "summary": f"{title} done",
        "metrics": metrics or {}, "data": data, "warnings": [], "duration_ms": 10}
    return {
        "id": "abcdef12-0000", "created_at": "2026-12-04T08:00:00", "finished_at": "2026-12-04T08:01:00",
        "status": "DONE", "trigger": "test", "replan_plan_id": None,
        "steps": [
            step("inputs", "Inputs", {"inputs": [{"entity": "lines", "row_count": 4, "status": "READY"}]}),
            step("plan", "Plan", {"deliveries": [{"order_id": "O1", "due_date": "2026-08-01", "status": "SCHEDULED"}]},
                 {"on_time_pct": 50.0, "orders_total": 2}),
            step("monitor", "Monitor", {"machines": [{"machine_id": "M1", "health": "OK"}], "lines": [], "alerts": []}),
            step("oee", "OEE", {"by_line": [{"line_id": "A", "oee_pct": 77.5}], "insights": ["Top loss: <x>"]}),
            step("replan", "Re-plan", {"compare": [{"kpi": "on_time_pct", "initial_plan": 50.0, "replan": 60.0}], "changed": []}),
            step("briefing", "Briefing", {"text": "- line one\n- <b>line two</b>"}),
        ],
    }


def test_excel_report_has_expected_sheets():
    wb = load_workbook(io.BytesIO(report_service.excel_report(_run())))
    for name in ("Summary", "Inputs", "Delivery plan", "Machines", "OEE by line", "Re-plan compare", "Agent briefing"):
        assert name in wb.sheetnames
    assert wb["Delivery plan"]["A2"].value == "O1"


def test_html_report_escapes_text_and_can_auto_print():
    page = report_service.html_report(_run(), auto_print=True)
    assert "&lt;b&gt;line two&lt;/b&gt;" in page and "<b>line two</b>" not in page
    assert "Top loss: &lt;x&gt;" in page
    assert "window.print()" in page
    assert "window.addEventListener('load'" not in report_service.html_report(_run(), auto_print=False)
