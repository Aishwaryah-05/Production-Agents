"""Overview page: planning, monitoring and OEE for one date range, shift and line.

All figures are deterministic. Monitoring and OEE are recalculated by their engines with the filters;
planning figures are re-counted from the saved plan's own order and schedule rows."""
from __future__ import annotations

import pandas as pd

from ..data.repository import MissingEntity, date_bounds, is_mapped, load_entity
from ..engines.common import pct
from ..engines.monitoring import monitoring_summary, resolve_window
from ..engines.oee import oee_summary
from ..services.settings_service import get_settings
from . import plan_store

UNSCHEDULED = {"UNSCHEDULED", "PARTIAL", "NO_LINE", "BEYOND_HORIZON", "WAITING_MATERIAL"}


def _day(v) -> str | None:
    return pd.Timestamp(v).date().isoformat() if v else None


def filter_options() -> dict:
    """Lines, shifts and date range available for the filters, plus the default window the engines use."""
    lines: set[str] = set()
    shifts: set[str] = set()
    for ent in ("lines", "production_actuals"):
        if is_mapped(ent):
            df = load_entity(ent)
            if "line_id" in df:
                lines |= {str(x) for x in df["line_id"].dropna().unique()}
            if "shift_id" in df:
                shifts |= {str(x) for x in df["shift_id"].dropna().unique()}
    lo, hi = date_bounds("production_actuals") if is_mapped("production_actuals") else (None, None)
    d_from, d_to = resolve_window("production_actuals", None, None, int(get_settings("monitoring")["default_days"])) \
        if hi else (None, None)
    head = plan_store.latest_plan_header()
    k = (plan_store.plan_result(head["id"]) or {}).get("kpis", {}) if head else {}
    return {"lines": sorted(lines), "shifts": sorted(shifts),
            "actuals_from": _day(lo), "actuals_to": _day(hi),
            "default_from": _day(d_from), "default_to": _day(d_to),
            "plan_from": k.get("horizon_start"), "plan_to": k.get("horizon_end")}


def filter_plan(res: dict, date_from: str | None, date_to: str | None, line_id: str | None, shift_id: str | None) -> dict:
    """Re-count the plan's KPIs for the orders that match the filters.

    Line or shift: orders with at least one scheduled slot on that line / shift (inside the dates, if given).
    Dates only: orders that run or are due in the range. Utilisation: daily line load inside the dates."""
    lo, hi = _day(date_from), _day(date_to)
    in_range = lambda d: bool(d) and (not lo or d[:10] >= lo) and (not hi or d[:10] <= hi)  # noqa: E731
    orders, sched = res.get("orders", []), res.get("schedule", [])
    if line_id or shift_id:
        rows = [s for s in sched if (not line_id or s.get("line_id") == line_id)
                and (not shift_id or str(s.get("shift_id")) == str(shift_id))
                and (not (lo or hi) or in_range(s.get("date")))]
        ids = {s["order_id"] for s in rows}
        sel = [o for o in orders if o["order_id"] in ids]
    elif lo or hi:
        running = {s["order_id"] for s in sched if in_range(s.get("date"))}
        sel = [o for o in orders if o["order_id"] in running or in_range(o.get("due_date"))]
    else:
        sel = orders

    scheduled = [o for o in sel if o.get("status") == "SCHEDULED"]
    on_time = sum(1 for o in sel if o.get("on_time"))
    base = res.get("kpis", {})
    kpis = {
        "horizon_start": base.get("horizon_start"), "horizon_end": base.get("horizon_end"),
        "orders_total": len(sel), "orders_scheduled": len(scheduled), "orders_on_time": on_time,
        "orders_late": sum(1 for o in scheduled if (o.get("late_days") or 0) > 0),
        "orders_unscheduled": sum(1 for o in sel if o.get("status") in UNSCHEDULED),
        "orders_waiting_material": sum(1 for o in sel if o.get("status") == "WAITING_MATERIAL"),
        "orders_late_material": sum(1 for o in sel if o.get("late_reason") == "Material"),
        "orders_late_capacity": sum(1 for o in sel if o.get("late_reason") == "Capacity"),
        "on_time_pct": pct(on_time, len(sel)), "total_qty": round(sum(float(o.get("quantity") or 0) for o in sel)),
    }

    # line load: the plan's own figure when no dates are chosen, else the daily rows in range
    if lo or hi:
        agg: dict[str, list[float]] = {}
        for u in res.get("daily_utilization", []):
            if in_range(u.get("date")) and (not line_id or u.get("line_id") == line_id):
                a = agg.setdefault(u["line_id"], [0.0, 0.0])
                a[0] += u.get("used_min") or 0
                a[1] += u.get("capacity_min") or 0
        util = [{"line_id": lid, "used_min": round(u, 1), "capacity_min": round(c, 1), "utilization_pct": pct(u, c) or 0.0}
                for lid, (u, c) in agg.items()]
    else:
        util = [dict(u) for u in res.get("line_utilization", []) if not line_id or u.get("line_id") == line_id]
    util.sort(key=lambda u: -(u.get("utilization_pct") or 0))
    if util:
        kpis["avg_utilization_pct"] = round(sum(u.get("utilization_pct") or 0 for u in util) / len(util), 1)
        kpis["bottleneck_line"] = util[0]["line_id"]
        kpis["bottleneck_utilization_pct"] = util[0].get("utilization_pct")
    filtered = bool(lo or hi or line_id or shift_id)
    return {"kpis": kpis, "line_utilization": util, "filtered": filtered,
            "recommendations": [] if filtered else res.get("recommendations", [])}


def overview(date_from=None, date_to=None, line_id=None, shift_id=None) -> dict:
    out: dict = {"filters": {"date_from": date_from, "date_to": date_to, "line_id": line_id, "shift_id": shift_id},
                 "plan": None, "monitoring": None, "oee": None, "warnings": []}
    head = plan_store.latest_plan_header()
    res = plan_store.plan_result(head["id"]) if head else None
    if res:
        out["plan"] = {**head, **filter_plan(res, date_from, date_to, line_id, shift_id)}
    try:
        out["monitoring"] = monitoring_summary(date_from, date_to, line_id, None, shift_id)
    except MissingEntity as e:
        out["warnings"].append(str(e))
    try:
        out["oee"] = oee_summary(date_from, date_to, line_id, None, shift_id)
    except MissingEntity as e:
        out["warnings"].append(str(e))
    return out
