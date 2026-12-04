"""
Production Planning engine (deterministic, data-agnostic).

Step-by-step finite-capacity, shift-bucketed planning pipeline:
  1. inputs     - Check readiness, row counts, freshness of upstream entities.
  2. demand     - Consolidate open demand orders, net produced qty, sort.
  3. rough_cut  - Weekly rough-cut capacity check (RCCP) minus maintenance windows.
  4. materials  - Available-to-promise (ATP) check and suggested purchase actions.
  5. schedule   - Finite-capacity shift-bucketed scheduling (fixed or OEE efficiency).
  6. labour     - Shift crew demand vs workforce_availability.
  7. exceptions - Ranked exceptions with owner team and recommended actions.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

import pandas as pd

from ..core.database import InboundOrder, SessionLocal
from ..data.canonical import ENTITIES
from ..data.repository import date_bounds, entity_row_count, is_mapped, load_entity
from ..services.settings_service import get_settings
from .common import norm_key, num, pct, priority_rank, records

PIPELINE_INPUT_ENTITIES: tuple[str, ...] = (
    "demand_orders",
    "lines",
    "inventory",
    "material_supply",
    "bom",
    "routing",
    "shift_calendar",
    "workforce_availability",
    "maintenance_windows",
    "production_actuals",
)
REQUIRED_INPUT_ENTITIES: frozenset[str] = frozenset({"demand_orders", "lines"})


@dataclass
class Bucket:
    idx: int
    date: dt.date
    shift_id: str
    start: dt.datetime
    end: dt.datetime
    minutes: float               # available (net of breaks) minutes


@dataclass
class PlanContext:
    """Shared state passed across the planning pipeline step functions."""
    params: dict = field(default_factory=dict)
    cfg: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    caps: dict[str, bool | str] = field(default_factory=dict)
    inputs_report: list[dict] = field(default_factory=list)
    orders: pd.DataFrame = field(default_factory=pd.DataFrame)
    demand_metrics: dict = field(default_factory=dict)
    demand_details: list[dict] = field(default_factory=list)
    start: dt.date | None = None
    start_reason: str = ""
    days: int = 0
    replay: bool = False
    lines: pd.DataFrame = field(default_factory=pd.DataFrame)
    line_rows: dict[str, dict] = field(default_factory=dict)
    line_stages: list[str] = field(default_factory=list)
    line_eff: dict[str, float] = field(default_factory=dict)
    line_eff_pct: dict[str, float] = field(default_factory=dict)
    prod_cycle: dict = field(default_factory=dict)
    stg: dict = field(default_factory=dict)
    stage_cycle: dict = field(default_factory=dict)
    stage_setup: dict = field(default_factory=dict)
    buckets: list[Bucket] = field(default_factory=list)
    cap_min: dict[str, list[float]] = field(default_factory=dict)
    used_min: dict[str, list[float]] = field(default_factory=dict)
    maint_summary: list[dict] = field(default_factory=list)
    rccp_weeks: list[dict] = field(default_factory=list)
    rccp_details: list[dict] = field(default_factory=list)
    material_analysis: list[dict] = field(default_factory=list)
    purchase_actions: list[dict] = field(default_factory=list)
    schedule_rows: list[dict] = field(default_factory=list)
    order_rows: list[dict] = field(default_factory=list)
    line_util: pd.DataFrame = field(default_factory=pd.DataFrame)
    util_rows: list[dict] = field(default_factory=list)
    shortages: list[dict] = field(default_factory=list)
    material_summary: list[dict] = field(default_factory=list)
    labour: dict = field(default_factory=lambda: {"by_shift": [], "summary": {}})
    kpis: dict = field(default_factory=dict)
    exceptions: list[dict] = field(default_factory=list)
    recommendations: list[dict] = field(default_factory=list)
    empty_message: str | None = None


# --------------------------------------------------------------------------- calendar
def _parse_hhmm(d: dt.date, hhmm: str) -> dt.datetime:
    h, m = (int(x) for x in str(hhmm).split(":")[:2])
    return dt.datetime.combine(d, dt.time(h, m))


def build_buckets(start: dt.date, days: int, cfg: dict, calendar: pd.DataFrame) -> list[Bucket]:
    defaults = {s["shift_id"]: s for s in cfg["default_shifts"]}
    cal_by_date = {}
    if calendar is not None and not calendar.empty and "date" in calendar:
        for d, grp in calendar.groupby(calendar["date"].dt.date):
            cal_by_date[d] = grp
    buckets: list[Bucket] = []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        rows = []
        if d in cal_by_date:
            for _, r in cal_by_date[d].iterrows():
                if "is_working_day" in r and pd.notna(r["is_working_day"]) and not bool(r["is_working_day"]):
                    continue
                sid = str(r.get("shift_id", "S"))
                brk = float(r["break_minutes"]) if pd.notna(r.get("break_minutes")) else \
                    float(defaults.get(sid, {}).get("break_minutes", 0))
                s_ts, e_ts = r.get("shift_start"), r.get("shift_end")
                if pd.notna(s_ts) and pd.notna(e_ts):
                    s_dt, e_dt = pd.Timestamp(s_ts).to_pydatetime(), pd.Timestamp(e_ts).to_pydatetime()
                elif sid in defaults:
                    s_dt = _parse_hhmm(d, defaults[sid]["start"])
                    e_dt = _parse_hhmm(d, defaults[sid]["end"])
                else:
                    s_dt = dt.datetime.combine(d, dt.time(0)) + dt.timedelta(hours=8 * len(rows))
                    e_dt = s_dt + dt.timedelta(hours=8)
                if e_dt <= s_dt:
                    e_dt += dt.timedelta(days=1)
                gross = (e_dt - s_dt).total_seconds() / 60
                if pd.isna(r.get("shift_start")) and pd.notna(r.get("planned_minutes")):
                    gross = float(r["planned_minutes"])
                rows.append((sid, s_dt, e_dt, max(gross - brk, 0)))
        elif d.weekday() in cfg["working_weekdays"]:
            for sid, s in defaults.items():
                s_dt, e_dt = _parse_hhmm(d, s["start"]), _parse_hhmm(d, s["end"])
                if e_dt <= s_dt:
                    e_dt += dt.timedelta(days=1)
                rows.append((sid, s_dt, e_dt, (e_dt - s_dt).total_seconds() / 60 - s.get("break_minutes", 0)))
        for sid, s_dt, e_dt, mins in sorted(rows, key=lambda x: x[1]):
            if mins > 0:
                buckets.append(Bucket(len(buckets), d, sid, s_dt, e_dt, mins))
    return buckets


# --------------------------------------------------------------------------- stages & rates
def product_stages(routing: pd.DataFrame, stations: pd.DataFrame, line_stages: list[str],
                   stage_sequence: list[str] | None) -> tuple[dict, dict, dict]:
    """Return ({product: [stage,...]}, {(product, stage): bottleneck_cycle_sec}, {(product, stage): setup_min})."""
    stages, cycle, setup = {}, {}, {}
    if routing is None or routing.empty:
        return stages, cycle, setup
    r = routing.copy()
    if "stage" not in r or r["stage"].isna().all():
        if stations is not None and not stations.empty and "station_id" in r and "stage" in stations:
            r = r.drop(columns=[c for c in ["stage"] if c in r]).merge(
                stations[["station_id", "stage"]].drop_duplicates("station_id"), on="station_id", how="left")
    if "stage" not in r:
        return stages, cycle, setup
    r["stage_key"] = r["stage"].map(norm_key)
    r["_row"] = range(len(r))
    for prod, g in r.groupby("product_id", sort=False):
        seq = list(dict.fromkeys(g.sort_values("_row")["stage_key"].tolist()))
        if stage_sequence:
            order = [norm_key(s) for s in stage_sequence]
            seq.sort(key=lambda s: order.index(s) if s in order else len(order))
        stages[prod] = [s for s in seq if s]
        for st, gs in g.groupby("stage_key"):
            if "cycle_time_sec" in gs and gs["cycle_time_sec"].notna().any():
                cycle[(prod, st)] = float(gs["cycle_time_sec"].max())
            if "setup_min" in gs and gs["setup_min"].notna().any():
                setup[(prod, st)] = float(gs["setup_min"].max())
    return stages, cycle, setup


# --------------------------------------------------------------------------- pure step helpers
def compute_readiness_status(
    mapped: bool,
    required: bool,
    row_count: int,
    latest_date: dt.date | dt.datetime | str | None,
    max_age_hours: float,
    now: dt.datetime | None = None,
) -> tuple[str, float | None]:
    """Classify an upstream entity as READY, STALE, MISSING, or OPTIONAL_MISSING."""
    if not mapped or row_count <= 0:
        return ("MISSING" if required else "OPTIONAL_MISSING"), None
    if latest_date is None or pd.isna(latest_date):
        return "READY", None
    now_dt = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if isinstance(latest_date, dt.datetime):
        ref = latest_date.replace(tzinfo=None) if latest_date.tzinfo else latest_date
    elif isinstance(latest_date, dt.date):
        ref = dt.datetime.combine(latest_date, dt.time(23, 59, 59))
    else:
        ts = pd.Timestamp(latest_date)
        ref = ts.to_pydatetime().replace(tzinfo=None)
        if ts.hour == 0 and ts.minute == 0 and ts.second == 0 and len(str(latest_date)) <= 10:
            ref = dt.datetime.combine(ref.date(), dt.time(23, 59, 59))
    age_hours = max(0.0, round((now_dt - ref).total_seconds() / 3600.0, 1))
    status = "STALE" if age_hours > float(max_age_hours) else "READY"
    return status, age_hours


def resolve_line_efficiency(
    line_ids: list[str],
    cfg: dict,
    oee_by_line: dict[str, float] | None = None,
    explicit_pct: float | None = None,
) -> tuple[dict[str, float], dict[str, float]]:
    """Return ({line_id: eff_fraction}, {line_id: eff_pct}) supporting fixed or OEE-bounded (40..95%)."""
    default_pct = float(explicit_pct if explicit_pct is not None else cfg["efficiency_pct"])
    use_oee = explicit_pct is None and cfg.get("efficiency_source", "fixed") == "oee" and oee_by_line
    eff_frac, eff_pct = {}, {}
    for lid in line_ids:
        if use_oee and oee_by_line.get(lid) is not None:
            raw = float(oee_by_line[lid])
            bounded = min(95.0, max(40.0, raw))
            eff_pct[lid] = round(bounded, 1)
        else:
            eff_pct[lid] = round(default_pct, 1)
        eff_frac[lid] = eff_pct[lid] / 100.0
    return eff_frac, eff_pct


def apply_maintenance_to_buckets(
    buckets: list[Bucket],
    line_ids: list[str],
    maint_df: pd.DataFrame | None,
    line_eff: dict[str, float],
) -> tuple[dict[str, list[float]], list[dict]]:
    """Subtract overlapping maintenance windows from shift bucket capacities."""
    cap_min = {lid: [b.minutes * line_eff[lid] for b in buckets] for lid in line_ids}
    if maint_df is None or maint_df.empty:
        return cap_min, []
    df = maint_df.dropna(subset=["line_id", "start_ts", "end_ts"]).copy()
    if "status" in df:
        cancelled = {"CANCELLED", "CANCELED", "REJECTED", "VOID"}
        df = df[~df["status"].map(norm_key).isin(cancelled)]
    if df.empty:
        return cap_min, []
    removed_by_line: dict[str, float] = defaultdict(float)
    windows_by_line: dict[str, int] = defaultdict(int)
    for _, row in df.iterrows():
        lid = str(row["line_id"]).strip()
        if lid not in cap_min:
            continue
        w_start = pd.Timestamp(row["start_ts"]).to_pydatetime().replace(tzinfo=None)
        w_end = pd.Timestamp(row["end_ts"]).to_pydatetime().replace(tzinfo=None)
        if w_end <= w_start:
            continue
        windows_by_line[lid] += 1
        eff = line_eff[lid]
        for b in buckets:
            ov_start = max(b.start, w_start)
            ov_end = min(b.end, w_end)
            if ov_end > ov_start:
                ov_min = (ov_end - ov_start).total_seconds() / 60.0
                deduct = ov_min * eff
                before = cap_min[lid][b.idx]
                cap_min[lid][b.idx] = max(0.0, before - deduct)
                removed_by_line[lid] += before - cap_min[lid][b.idx]
    summary = [
        {"line_id": lid, "windows": windows_by_line[lid], "capacity_removed_min": round(removed_by_line[lid], 1)}
        for lid in sorted(windows_by_line)
    ]
    return cap_min, summary


def _iso_week_label(d: dt.date) -> str:
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def compute_rough_cut_weeks(
    orders: pd.DataFrame,
    buckets: list[Bucket],
    lines: pd.DataFrame,
    line_rows: dict[str, dict],
    stg: dict,
    stage_cycle: dict,
    stage_setup: dict,
    prod_cycle: dict,
    cfg: dict,
    cap_min: dict[str, list[float]],
) -> tuple[list[dict], list[dict]]:
    """Compute weekly Rough-Cut Capacity Check (RCCP) by week x stage and week x line."""
    if not buckets or lines.empty:
        return [], []
    line_stages = list(dict.fromkeys(lines["stage_key"].tolist()))
    start_date, end_date = buckets[0].date, buckets[-1].date

    def stages_for(prod: str) -> list[str]:
        if prod in stg:
            s = [x for x in stg[prod] if x in line_stages]
            if s:
                return s
        return line_stages if len(line_stages) > 1 or line_stages[0] else ["ALL"]

    def rate_per_min(line_row: dict, prod: str, stage: str) -> float:
        cap = line_row.get("capacity_per_hour")
        if cap is not None and pd.notna(cap) and cap > 0:
            return float(cap) / 60.0
        ct = stage_cycle.get((prod, stage)) or prod_cycle.get(prod)
        if ct and ct > 0:
            return 60.0 / float(ct)
        return float(cfg["default_capacity_per_hour"]) / 60.0

    avail_line_week: dict[tuple[str, str], float] = defaultdict(float)
    weeks_ordered: list[str] = []
    seen_w: set[str] = set()
    for b in buckets:
        wk = _iso_week_label(b.date)
        if wk not in seen_w:
            seen_w.add(wk)
            weeks_ordered.append(wk)
        for lid in line_rows:
            avail_line_week[(wk, lid)] += cap_min[lid][b.idx] / 60.0

    req_line_week: dict[tuple[str, str], float] = defaultdict(float)
    for _, o in orders.iterrows():
        prod = o["product_id"]
        qty = float(o["quantity"])
        due = o["due_date"].date() if pd.notna(o.get("due_date")) else start_date
        target_d = min(max(due, start_date), end_date)
        wk = _iso_week_label(target_d)
        plant = None if pd.isna(o.get("plant_id", None)) else o.get("plant_id")
        for stage in stages_for(prod):
            cand = lines[lines["stage_key"] == stage] if stage != "ALL" else lines
            if plant is not None and "plant_id" in cand:
                same = cand[cand["plant_id"] == plant]
                if not same.empty:
                    cand = same
            elig = cand["line_id"].tolist()
            if not elig:
                continue
            setup = stage_setup.get((prod, stage), 0.0)
            avg_rpm = sum(rate_per_min(line_rows[lid], prod, stage) for lid in elig) / len(elig)
            hours_needed = (qty / max(avg_rpm, 1e-6) + setup) / 60.0
            share = hours_needed / len(elig)
            for lid in elig:
                req_line_week[(wk, lid)] += share

    details: list[dict] = []
    stage_agg: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for wk in weeks_ordered:
        for lid, lrow in line_rows.items():
            req_h = req_line_week.get((wk, lid), 0.0)
            av_h = avail_line_week.get((wk, lid), 0.0)
            load = round(100.0 * req_h / av_h, 1) if av_h > 0 else (999.0 if req_h > 0 else 0.0)
            st = lrow["stage_key"]
            details.append({
                "week": wk,
                "line_id": lid,
                "stage": st,
                "plant_id": lrow.get("plant_id"),
                "required_hours": round(req_h, 1),
                "available_hours": round(av_h, 1),
                "load_pct": load,
                "overloaded": load > 100.0,
            })
            stage_agg[(wk, st)][0] += req_h
            stage_agg[(wk, st)][1] += av_h

    weekly_stage = []
    for (wk, st), (req_h, av_h) in sorted(stage_agg.items()):
        load = round(100.0 * req_h / av_h, 1) if av_h > 0 else (999.0 if req_h > 0 else 0.0)
        weekly_stage.append({
            "week": wk,
            "stage": st,
            "required_hours": round(req_h, 1),
            "available_hours": round(av_h, 1),
            "load_pct": load,
            "overloaded": load > 100.0,
        })
    return weekly_stage, details


def build_exceptions(
    order_rows: list[dict],
    material_summary: list[dict],
    rccp_details: list[dict],
    labour: dict,
    maint_summary: list[dict],
) -> list[dict]:
    """Collect late orders, shortages, overloaded weeks, and short shifts into one ranked list."""
    ex: list[dict] = []
    for o in order_rows:
        if o.get("late_days", 0) > 0:
            cause = o.get("late_reason") or "Capacity"
            owner = "supply_chain" if cause == "Material" else "planning"
            action = (
                f"Expedite gating materials ({', '.join(o.get('gating_materials') or ['components'])})"
                if cause == "Material"
                else "Add overtime / shift or rebalance across parallel lines"
            )
            ex.append({
                "severity": "high" if o["late_days"] >= 7 else "medium",
                "category": "Late order",
                "entity": o["order_id"],
                "detail": f"{o['product_id']} ({o['quantity']:,.0f} units) late by {o['late_days']} days ({cause})",
                "recommended_action": action,
                "owner_team": owner,
                "_rank": o["late_days"],
            })
        elif o.get("status") in ("UNSCHEDULED", "PARTIAL", "NO_LINE", "WAITING_MATERIAL"):
            owner = "supply_chain" if o["status"] == "WAITING_MATERIAL" else "planning"
            ex.append({
                "severity": "high",
                "category": "Unscheduled order",
                "entity": o["order_id"],
                "detail": f"{o['product_id']} status {o['status']} (due {o.get('due_date') or '-'})",
                "recommended_action": "Expedite incoming supply or extend planning horizon / capacity",
                "owner_team": owner,
                "_rank": 50,
            })

    for m in material_summary:
        if m.get("short_qty", 0) > 0:
            ex.append({
                "severity": "high",
                "category": "Material shortage",
                "entity": m["material_id"],
                "detail": f"Short {m['short_qty']:,.0f} units (need {m['required_qty']:,.0f}, start {m['available_at_start']:,.0f}, incoming {m['incoming_qty']:,.0f})",
                "recommended_action": f"Expedite or raise PO for {m['short_qty']:,.0f} units of {m['material_id']}",
                "owner_team": "supply_chain",
                "_rank": 40,
            })

    for w in rccp_details:
        if w.get("overloaded"):
            has_maint = any(ms["line_id"] == w["line_id"] for ms in maint_summary)
            ex.append({
                "severity": "high" if w["load_pct"] > 120 else "medium",
                "category": "Overloaded week",
                "entity": f"{w['week']} · {w['line_id']}",
                "detail": f"Load {w['load_pct']}% ({w['required_hours']}h needed vs {w['available_hours']}h available)",
                "recommended_action": (
                    "Reschedule planned maintenance or shift load to parallel lines"
                    if has_maint else "Add overtime shift or pull orders into earlier weeks"
                ),
                "owner_team": "maintenance" if has_maint else "planning",
                "_rank": int(w["load_pct"] - 100),
            })

    for sh in labour.get("by_shift", []):
        gap = sh.get("gap")
        if gap is not None and gap < 0:
            ex.append({
                "severity": "medium",
                "category": "Workforce shortage",
                "entity": f"{sh['date']} {sh['shift_id']}",
                "detail": f"Need {sh['headcount_required']} people, {sh['headcount_available']} available (short {abs(gap)})",
                "recommended_action": "Assign cross-trained operators or approve shift overtime",
                "owner_team": "workforce",
                "_rank": int(abs(gap) * 5),
            })

    sev_rank = {"high": 0, "medium": 1, "low": 2}
    ex.sort(key=lambda r: (sev_rank.get(r["severity"], 3), -r.pop("_rank", 0)))
    return ex


def compute_adherence(schedule_rows: list[dict], actuals_df: pd.DataFrame | None = None) -> tuple[list[dict], dict]:
    """Compare scheduled quantities per (date, line_id) against production_actuals."""
    if not schedule_rows:
        return [], {"waiting": True, "message": "No scheduled rows to compare."}
    sch = pd.DataFrame(schedule_rows)
    planned = sch.groupby(["date", "line_id"], as_index=False)["qty"].sum().rename(columns={"qty": "planned_qty"})
    if actuals_df is None:
        if not is_mapped("production_actuals"):
            return [], {"waiting": True, "message": "Waiting for production data (production_actuals not mapped)."}
        d_min = pd.Timestamp(planned["date"].min()).date()
        d_max = pd.Timestamp(planned["date"].max()).date()
        actuals_df = load_entity("production_actuals", date_from=d_min, date_to=d_max)
    if actuals_df is None or actuals_df.empty:
        return [], {"waiting": True, "message": "Waiting for production data for this plan horizon."}
    act = actuals_df.copy()
    act["date"] = pd.to_datetime(act["date"]).dt.strftime("%Y-%m-%d")
    act_agg = act.groupby(["date", "line_id"], as_index=False)["actual_qty"].sum()
    merged = planned.merge(act_agg, on=["date", "line_id"], how="inner")
    if merged.empty:
        return [], {"waiting": True, "message": "Waiting for production data matching scheduled line-days."}
    merged["planned_qty"] = merged["planned_qty"].round(1)
    merged["actual_qty"] = merged["actual_qty"].round(1)
    merged["adherence_pct"] = (100.0 * merged["actual_qty"] / merged["planned_qty"].replace(0, float("nan"))).round(1)
    merged["variance_qty"] = (merged["actual_qty"] - merged["planned_qty"]).round(1)
    tot_plan = float(merged["planned_qty"].sum())
    tot_act = float(merged["actual_qty"].sum())
    summary = {
        "waiting": False,
        "rows_matched": int(len(merged)),
        "planned_qty": round(tot_plan, 1),
        "actual_qty": round(tot_act, 1),
        "overall_adherence_pct": pct(tot_act, tot_plan),
    }
    return records(merged.sort_values(["date", "line_id"])), summary


# --------------------------------------------------------------------------- pipeline steps
def check_inputs_readiness(cfg: dict | None = None) -> dict:
    """Step 1 standalone check (used by GET /api/planning/pipeline/readiness and step_inputs)."""
    cfg = cfg or get_settings("planning")
    age_limits = cfg.get("input_max_age_hours") or {}
    now_dt = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    rows: list[dict] = []
    warnings: list[str] = []
    missing_required: list[str] = []

    for name in PIPELINE_INPUT_ENTITIES:
        ent = ENTITIES[name]
        req = name in REQUIRED_INPUT_ENTITIES
        mapped = is_mapped(name)
        cnt = entity_row_count(name) if (mapped or name == "demand_orders") else 0
        if name == "demand_orders" and not mapped and cnt > 0:
            mapped = True
        _, hi = date_bounds(name) if mapped else (None, None)
        max_age = float(age_limits.get(name, 48 if name in {"demand_orders", "inventory", "material_supply", "production_actuals", "workforce_availability", "maintenance_windows"} else 168))
        status, age_h = compute_readiness_status(mapped, req, cnt, hi, max_age, now=now_dt)
        if status == "MISSING":
            missing_required.append(name)
        elif status == "OPTIONAL_MISSING":
            warnings.append(f"Optional input '{name}' ({ent.label}) is not mapped.")
        elif status == "STALE":
            warnings.append(f"Input '{name}' is stale ({age_h:.0f}h old, threshold {max_age:.0f}h).")
        rows.append({
            "entity": name,
            "label": ent.label,
            "provider_hint": ent.provider_hint,
            "required": req,
            "mapped": mapped,
            "row_count": cnt,
            "latest_date": str(hi)[:19] if hi is not None else None,
            "age_hours": age_h,
            "max_age_hours": max_age,
            "status": status,
        })

    ready_count = sum(1 for r in rows if r["status"] == "READY")
    stale_count = sum(1 for r in rows if r["status"] == "STALE")
    opt_missing = sum(1 for r in rows if r["status"] == "OPTIONAL_MISSING")
    ok = len(missing_required) == 0
    if not ok:
        summary = f"Missing required inputs: {', '.join(missing_required)}"
    else:
        summary = f"{ready_count} ready, {stale_count} stale, {opt_missing} optional missing"
    return {
        "ok": ok,
        "can_run": ok,
        "missing_required": missing_required,
        "summary": summary,
        "metrics": {
            "total": len(rows),
            "ready": ready_count,
            "stale": stale_count,
            "missing": len(missing_required),
            "optional_missing": opt_missing,
        },
        "details": rows,
        "warnings": warnings,
    }


def step_inputs(ctx: PlanContext) -> dict:
    res = check_inputs_readiness(ctx.cfg)
    ctx.inputs_report = res["details"]
    ctx.warnings.extend(res["warnings"])
    if not res["ok"]:
        raise ValueError(res["summary"])
    return {
        "status": "WARNING" if res["metrics"]["stale"] or res["metrics"]["optional_missing"] else "DONE",
        "summary": res["summary"],
        "metrics": res["metrics"],
        "details": res["details"],
        "warnings": res["warnings"],
    }


def step_demand(ctx: PlanContext) -> dict:
    params, cfg = ctx.params, ctx.cfg
    orders = load_entity("demand_orders", required=True)
    if orders.empty:
        ctx.empty_message = "No demand orders found. Map 'demand_orders' or push orders via /api/integration/demand-orders."
        raise ValueError(ctx.empty_message)
    if "status" in orders:
        open_set = {norm_key(s) for s in cfg["open_statuses"]}
        orders = orders[orders["status"].isna() | orders["status"].map(norm_key).isin(open_set)]
    if params.get("plant_id") and "plant_id" in orders:
        orders = orders[orders["plant_id"] == params["plant_id"]]
    if params.get("order_ids"):
        orders = orders[orders["order_id"].isin(params["order_ids"])]
    orders = orders.dropna(subset=["order_id", "product_id", "quantity"])
    orders = orders[orders["quantity"] > 0].drop_duplicates("order_id")
    if orders.empty:
        ctx.empty_message = "No open orders to plan with the current filters / open statuses."
        raise ValueError(ctx.empty_message)

    today = dt.date.today()
    if params.get("start_date"):
        start = pd.Timestamp(params["start_date"]).date()
        start_reason = "Chosen by user"
    elif orders["due_date"].max() is not pd.NaT and orders["due_date"].max().date() >= today:
        start = today
        start_reason = "Today"
    else:
        base = orders["release_date"].min() if "release_date" in orders and orders["release_date"].notna().any() \
            else orders["due_date"].min() - pd.Timedelta(days=7)
        start = base.date()
        start_reason = "Earliest order release date (sample/historic data detected)"
    days = int(params.get("horizon_days") or cfg["horizon_days"] or 0)
    if days <= 0:
        days = int(min(max((orders["due_date"].max().date() - start).days + 14, 14), 180))
    ctx.start, ctx.start_reason, ctx.days = start, start_reason, days
    ctx.replay = start < today - dt.timedelta(days=7)

    netted_units = 0.0
    if is_mapped("production_actuals"):
        act = load_entity("production_actuals", date_to=start - dt.timedelta(days=1))
        if not act.empty and "order_id" in act:
            qty_col = "good_qty" if "good_qty" in act else "actual_qty"
            produced = act.groupby("order_id")[qty_col].sum()
            orders["produced_qty"] = orders["order_id"].map(produced).fillna(0)
            before_sum = float(orders["quantity"].sum())
            orders["quantity"] = (orders["quantity"] - orders["produced_qty"]).clip(lower=0)
            netted_units = max(0.0, before_sum - float(orders["quantity"].sum()))
            orders = orders[orders["quantity"] > 0]
            ctx.caps["netted_produced_qty"] = True

    porder = [norm_key(p) for p in cfg["priority_order"]]
    orders["_prio"] = orders["priority"].map(lambda v: priority_rank(v, porder)) if "priority" in orders else 0
    if "release_date" not in orders:
        orders["release_date"] = pd.NaT
    orders = orders.sort_values(["_prio", "due_date", "release_date"], na_position="last")

    inbound_sources: dict[str, str] = {}
    try:
        with SessionLocal() as s:
            inbound_sources = {o.order_id: (o.source or "api") for o in s.query(InboundOrder).all()}
    except Exception:
        pass
    orders["source"] = orders["order_id"].map(lambda x: inbound_sources.get(x, "mapped_table"))
    ctx.orders = orders

    by_prio = orders["priority"].fillna("UNSET").astype(str).value_counts().to_dict() if "priority" in orders else {}
    by_plant = orders["plant_id"].fillna("UNSET").astype(str).value_counts().to_dict() if "plant_id" in orders else {}
    by_source = orders["source"].value_counts().to_dict()
    tot_units = round(float(orders["quantity"].sum()), 0)
    ctx.demand_metrics = {
        "orders": int(len(orders)),
        "units": tot_units,
        "netted_units": round(netted_units, 0),
        "by_priority": by_prio,
        "by_plant": by_plant,
        "by_source": by_source,
    }
    cols = [c for c in ("order_id", "product_id", "quantity", "due_date", "priority", "plant_id", "source") if c in orders]
    ctx.demand_details = records(orders[cols], 100)
    return {
        "status": "DONE",
        "summary": f"{len(orders)} open orders ({tot_units:,.0f} units) consolidated from {len(by_source)} source(s)",
        "metrics": ctx.demand_metrics,
        "details": ctx.demand_details,
        "warnings": [],
    }


def step_rough_cut(ctx: PlanContext) -> dict:
    params, cfg = ctx.params, ctx.cfg
    lines = load_entity("lines", required=True).dropna(subset=["line_id"]).drop_duplicates("line_id")
    if params.get("plant_id") and "plant_id" in lines:
        lines = lines[lines["plant_id"] == params["plant_id"]]
    if lines.empty:
        ctx.empty_message = "No production lines found in the 'lines' mapping."
        raise ValueError(ctx.empty_message)
    lines["stage_key"] = lines["stage"].map(norm_key) if "stage" in lines else "ALL"
    ctx.lines = lines
    ctx.line_stages = list(dict.fromkeys(lines["stage_key"].tolist()))

    products = load_entity("products")
    if not products.empty and "cycle_time_sec" in products:
        ctx.prod_cycle = products.dropna(subset=["cycle_time_sec"]).set_index("product_id")["cycle_time_sec"].to_dict()

    routing = load_entity("routing")
    stations = load_entity("stations")
    ctx.stg, ctx.stage_cycle, ctx.stage_setup = product_stages(routing, stations, ctx.line_stages, cfg.get("stage_sequence"))
    ctx.caps["routing"] = bool(ctx.stg)
    step_warns: list[str] = []
    no_line_stages = sorted({s for ss in ctx.stg.values() for s in ss} - set(ctx.line_stages))
    if no_line_stages:
        msg = f"Routing stages without a line were not scheduled (treated as off-line): {', '.join(no_line_stages)}"
        step_warns.append(msg)
        ctx.warnings.append(msg)

    calendar = load_entity("shift_calendar", date_from=ctx.start, date_to=ctx.start + dt.timedelta(days=ctx.days))
    ctx.caps["shift_calendar"] = not calendar.empty
    ctx.buckets = build_buckets(ctx.start, ctx.days, cfg, calendar)
    if not ctx.buckets:
        ctx.empty_message = "No working shifts in the planning horizon. Check calendar / working weekdays."
        raise ValueError(ctx.empty_message)

    ctx.line_rows = {r["line_id"]: r for r in lines.to_dict("records")}
    line_ids = list(ctx.line_rows.keys())

    # Resolve efficiency (fixed or OEE lookback)
    oee_map: dict[str, float] | None = None
    explicit_eff = params.get("efficiency_pct")
    if explicit_eff is None and cfg.get("efficiency_source", "fixed") == "oee":
        if is_mapped("production_actuals"):
            try:
                from .monitoring import resolve_window
                from .oee import oee_summary
                lookback = int(cfg.get("oee_lookback_days") or 30)
                w_start, w_end = resolve_window("production_actuals", None, None, lookback)
                oee_res = oee_summary(w_start.isoformat(), w_end.isoformat())
                oee_map = {r["line_id"]: r["oee_pct"] for r in oee_res.get("by_line", []) if r.get("oee_pct") is not None}
                ctx.caps["oee_efficiency"] = bool(oee_map)
            except Exception as e:  # noqa: BLE001
                step_warns.append(f"OEE efficiency lookup failed ({e}); fell back to fixed efficiency.")
        else:
            step_warns.append("efficiency_source='oee' set but production_actuals is not mapped; using fixed efficiency.")

    ctx.line_eff, ctx.line_eff_pct = resolve_line_efficiency(line_ids, cfg, oee_map, explicit_eff)

    # Subtract maintenance windows if mapped
    maint_df = pd.DataFrame()
    if is_mapped("maintenance_windows"):
        w_start = ctx.start
        w_end = ctx.start + dt.timedelta(days=ctx.days)
        maint_df = load_entity("maintenance_windows", date_from=w_start, date_to=w_end)
        ctx.caps["maintenance_windows"] = not maint_df.empty
    else:
        ctx.caps["maintenance_windows"] = False
        step_warns.append("Optional input 'maintenance_windows' not mapped; full shift capacity assumed.")

    ctx.cap_min, ctx.maint_summary = apply_maintenance_to_buckets(ctx.buckets, line_ids, maint_df, ctx.line_eff)
    ctx.used_min = {lid: [0.0] * len(ctx.buckets) for lid in line_ids}

    ctx.rccp_weeks, ctx.rccp_details = compute_rough_cut_weeks(
        ctx.orders, ctx.buckets, ctx.lines, ctx.line_rows, ctx.stg, ctx.stage_cycle, ctx.stage_setup, ctx.prod_cycle, cfg, ctx.cap_min
    )
    overloaded = [r for r in ctx.rccp_details if r["overloaded"]]
    peak_load = max((r["load_pct"] for r in ctx.rccp_details), default=0.0)
    if overloaded:
        step_warns.append(f"{len(overloaded)} week-line slot(s) exceed 100% rough-cut load (peak {peak_load}%).")
    maint_mins = round(sum(m["capacity_removed_min"] for m in ctx.maint_summary), 1)
    return {
        "status": "WARNING" if overloaded else "DONE",
        "summary": f"{len(ctx.rccp_weeks)} week-stages checked; {len(overloaded)} overloaded (peak {peak_load}%, {maint_mins} maint min removed)",
        "metrics": {
            "weeks": len({r["week"] for r in ctx.rccp_details}),
            "overloaded_slots": len(overloaded),
            "peak_load_pct": peak_load,
            "maintenance_removed_min": maint_mins,
            "efficiency_source": "oee" if (explicit_eff is None and cfg.get("efficiency_source") == "oee" and oee_map) else "fixed",
            "line_efficiency_pct": ctx.line_eff_pct,
        },
        "details": ctx.rccp_details,
        "warnings": step_warns,
    }


def step_materials(ctx: PlanContext) -> dict:
    has_plant = "plant_id" in ctx.orders and ctx.orders["plant_id"].notna().any()
    supply_mode = ctx.cfg.get("supply_mode", "auto")
    if supply_mode == "auto":
        supply_mode = "full" if ctx.replay else "outstanding"
    mm = MaterialModel.build(ctx.start, supply_mode, has_plant, ctx.caps)
    if mm is None:
        ctx.material_analysis = []
        ctx.purchase_actions = []
        return {
            "status": "WARNING",
            "summary": "BOM not mapped; material availability check skipped",
            "metrics": {"materials_checked": 0, "short_materials": 0, "purchase_actions": 0},
            "details": [],
            "warnings": ["Optional input 'bom' is not mapped; orders will schedule without material constraints."],
        }

    # Run non-destructive ATP preview in order sequence
    gating_counts: dict = defaultdict(int)
    first_short: dict = {}
    for _, o in ctx.orders.iterrows():
        prod = o["product_id"]
        if not mm.has_bom(prod):
            continue
        qty = float(o["quantity"])
        plant = None if pd.isna(o.get("plant_id", None)) else o.get("plant_id")
        rel = o.get("release_date")
        need_d = max(ctx.start, pd.Timestamp(rel).date() if pd.notna(rel) else ctx.start)
        gating = mm.gating(plant, prod, qty, need_d)
        for m in gating:
            gating_counts[(plant, m) if mm.use_plant else m] += 1
            k = mm._key(plant, m)
            if k not in first_short or need_d < first_short[k]:
                first_short[k] = need_d
        mm.commit(plant, prod, qty, need_d, o["order_id"], short=bool(gating))

    summary_rows = mm.summary()
    actions: list[dict] = []
    for row in summary_rows:
        k = (row["plant_id"], row["material_id"]) if mm.use_plant else row["material_id"]
        net = round(row["available_at_start"] + row["incoming_qty"] - row["required_qty"], 1)
        row["net_qty"] = net
        row["first_short_date"] = first_short[k].isoformat() if k in first_short else None
        row["gating_order_count"] = gating_counts.get(k, 0)
        if row["short_qty"] > 0 or row["gating_order_count"] > 0:
            actions.append({
                "material_id": row["material_id"],
                "plant_id": row["plant_id"],
                "qty_to_expedite": row["short_qty"] if row["short_qty"] > 0 else max(0.0, round(-net, 1)),
                "need_by_date": row["first_short_date"] or ctx.start.isoformat(),
                "gating_orders": row["gating_order_count"],
                "action": "Order more" if net < 0 else "Expedite incoming PO",
            })

    ctx.material_analysis = summary_rows
    ctx.purchase_actions = actions
    short_mats = sum(1 for r in summary_rows if r["short_qty"] > 0)
    delayed_mats = sum(1 for r in summary_rows if r["gating_order_count"] > 0)
    return {
        "status": "WARNING" if (short_mats or delayed_mats) else "DONE",
        "summary": f"{len(summary_rows)} materials checked; {short_mats} net short, {delayed_mats} gating orders ({len(actions)} purchase actions)",
        "metrics": {
            "materials_checked": len(summary_rows),
            "short_materials": short_mats,
            "gating_materials": delayed_mats,
            "purchase_actions": len(actions),
        },
        "details": summary_rows,
        "purchase_actions": actions,
        "warnings": [],
    }


def step_schedule(ctx: PlanContext) -> dict:
    cfg = ctx.cfg
    orders, lines, line_rows = ctx.orders, ctx.lines, ctx.line_rows
    buckets, cap_min, used_min = ctx.buckets, ctx.cap_min, ctx.used_min
    stg, stage_cycle, stage_setup, prod_cycle = ctx.stg, ctx.stage_cycle, ctx.stage_setup, ctx.prod_cycle
    line_stages = ctx.line_stages

    def stages_for(prod: str) -> list[str]:
        if prod in stg:
            s = [x for x in stg[prod] if x in line_stages]
            if s:
                return s
        return line_stages if len(line_stages) > 1 or line_stages[0] else ["ALL"]

    def rate_per_min(line_row, prod, stage) -> float:
        cap = line_row.get("capacity_per_hour")
        if cap is not None and pd.notna(cap) and cap > 0:
            return float(cap) / 60.0
        ct = stage_cycle.get((prod, stage)) or prod_cycle.get(prod)
        if ct and ct > 0:
            return 60.0 / float(ct)
        return float(cfg["default_capacity_per_hour"]) / 60.0

    def eligible(order, stage):
        cand = lines[lines["stage_key"] == stage] if stage != "ALL" else lines
        if "plant_id" in order and pd.notna(order.get("plant_id")) and "plant_id" in cand:
            same = cand[cand["plant_id"] == order["plant_id"]]
            if not same.empty:
                cand = same
        return cand["line_id"].tolist()

    def simulate(lid, ready: dt.datetime, minutes_needed: float, setup_min: float):
        allocs, remaining, first = [], minutes_needed + setup_min, True
        for b in buckets:
            if b.end <= ready:
                continue
            cap, used = cap_min[lid][b.idx], used_min[lid][b.idx]
            if cap <= 0.01:
                continue
            dur = (b.end - b.start).total_seconds() / 60
            if ready > b.start:
                frac = (ready - b.start).total_seconds() / 60 / dur
                used = max(used, frac * cap)
            free = cap - used
            if free <= 0.01:
                continue
            take = min(free, remaining)
            s = b.start + dt.timedelta(minutes=dur * used / cap)
            e = b.start + dt.timedelta(minutes=dur * (used + take) / cap)
            setup_part = min(take, setup_min) if first else 0
            allocs.append({"bucket": b.idx, "offset": used, "minutes": take, "setup": setup_part, "start": s, "end": e})
            if first:
                setup_min = 0
                first = False
            remaining -= take
            if remaining <= 0.01:
                break
        return allocs, remaining

    supply_mode = cfg.get("supply_mode", "auto")
    if supply_mode == "auto":
        supply_mode = "full" if ctx.replay else "outstanding"
    has_plant = "plant_id" in orders and orders["plant_id"].notna().any()
    mm = MaterialModel.build(ctx.start, supply_mode, has_plant, ctx.caps)
    material_constrained = bool(cfg.get("material_constrained", True)) and mm is not None

    schedule_rows, order_rows = [], []
    for _, o in orders.iterrows():
        prod = o["product_id"]
        qty = float(o["quantity"])
        plant = None if pd.isna(o.get("plant_id", None)) else o.get("plant_id")
        rel = o.get("release_date")
        ready = max(dt.datetime.combine(ctx.start, dt.time(0)), pd.Timestamp(rel).to_pydatetime() if pd.notna(rel) else dt.datetime.min)
        o_start, o_end, status, stage_info = None, None, "SCHEDULED", []
        mat_status, mat_ready, late_reason, gating = "NOT_CHECKED", None, None, []
        if mm is not None:
            if not mm.has_bom(prod):
                mat_status = "NO_BOM"
            elif material_constrained:
                gating = mm.gating(plant, prod, qty, ready.date())
                mat_ready = mm.ready_date(plant, prod, qty, ready.date()) if gating else ready.date()
                if mat_ready is None:
                    mat_status = "SHORT"
                else:
                    mat_status = "OK" if not gating else "DELAYED"
                    if mat_ready > ready.date():
                        ready = dt.datetime.combine(mat_ready, dt.time(0))
        for stage in stages_for(prod):
            elig = eligible(o, stage)
            if not elig:
                status = "NO_LINE"
                ctx.warnings.append(f"No eligible line for order {o['order_id']} stage {stage}")
                continue
            best = None
            for lid in elig:
                rpm = rate_per_min(line_rows[lid], prod, stage)
                need = qty / rpm
                setup = stage_setup.get((prod, stage), 0.0)
                allocs, rem = simulate(lid, ready, need, setup)
                if not allocs:
                    continue
                key = (rem > 0.01, allocs[-1]["end"])
                if best is None or key < best[0]:
                    best = (key, lid, allocs, rem, rpm)
            if best is None:
                status = ("WAITING_MATERIAL" if mat_status == "DELAYED" else "BEYOND_HORIZON") \
                    if ready.date() > buckets[-1].date else "UNSCHEDULED"
                break
            _, lid, allocs, rem, rpm = best
            for a in allocs:
                used_min[lid][a["bucket"]] = a["offset"] + a["minutes"]
                b = buckets[a["bucket"]]
                prod_minutes = a["minutes"] - a["setup"]
                schedule_rows.append({
                    "order_id": o["order_id"], "product_id": prod, "stage": stage, "line_id": lid,
                    "date": b.date.isoformat(), "shift_id": b.shift_id,
                    "start": a["start"].isoformat(timespec="minutes"), "end": a["end"].isoformat(timespec="minutes"),
                    "qty": round(prod_minutes * rpm, 1), "run_minutes": round(prod_minutes, 1),
                    "setup_minutes": round(a["setup"], 1),
                })
            s_start, s_end = allocs[0]["start"], allocs[-1]["end"]
            stage_info.append({"stage": stage, "line_id": lid, "start": s_start.isoformat(timespec="minutes"),
                               "end": s_end.isoformat(timespec="minutes")})
            o_start = s_start if o_start is None else min(o_start, s_start)
            o_end = s_end if o_end is None else max(o_end, s_end)
            if rem > 0.01:
                status = "PARTIAL"
                break
            ready = allocs[0]["end"] if cfg["stage_overlap"] else s_end
        if mm is not None and o_start is not None and mm.has_bom(prod):
            if not material_constrained:
                mat_status = "OK" if mm.ready_date(plant, prod, qty, o_start.date(), only_that_day=True) else "SHORT"
            mm.commit(plant, prod, qty, o_start.date(), o["order_id"], short=(mat_status == "SHORT"))
        due = o["due_date"].date() if pd.notna(o["due_date"]) else None
        late_days = (o_end.date() - due).days if (o_end and due) else None
        on_time = status == "SCHEDULED" and late_days is not None and late_days <= 0
        if late_days and late_days > 0:
            late_reason = "Material" if mat_status == "DELAYED" else "Capacity"
        order_rows.append({
            "order_id": o["order_id"], "product_id": prod, "quantity": round(qty, 1),
            "priority": None if pd.isna(o.get("priority")) else str(o.get("priority")),
            "plant_id": None if pd.isna(o.get("plant_id", None)) else o.get("plant_id"),
            "due_date": due.isoformat() if due else None,
            "planned_start": o_start.isoformat(timespec="minutes") if o_start else None,
            "planned_finish": o_end.isoformat(timespec="minutes") if o_end else None,
            "status": status, "on_time": on_time, "late_days": late_days if (late_days or 0) > 0 else 0,
            "stages": stage_info, "material_status": mat_status,
            "material_ready_date": mat_ready.isoformat() if mat_ready else None, "late_reason": late_reason,
            "gating_materials": gating[:5],
        })

    # Utilisation
    util_rows = []
    for lid in line_rows:
        by_date = defaultdict(lambda: [0.0, 0.0])
        for b in buckets:
            by_date[b.date][0] += used_min[lid][b.idx]
            by_date[b.date][1] += cap_min[lid][b.idx]
        for d, (u, c) in sorted(by_date.items()):
            util_rows.append({"line_id": lid, "date": d.isoformat(), "used_min": round(u, 1),
                              "capacity_min": round(c, 1), "utilization_pct": pct(u, c)})
    util = pd.DataFrame(util_rows)
    last_used_bucket = max((i for lid in used_min for i, u in enumerate(used_min[lid]) if u > 0), default=0)
    active_util = util[pd.to_datetime(util["date"]).dt.date <= buckets[last_used_bucket].date] if not util.empty else util
    line_util = (active_util.groupby("line_id")[["used_min", "capacity_min"]].sum()
                 .assign(utilization_pct=lambda d: (100 * d.used_min / d.capacity_min.replace(0, float("nan"))).fillna(0).round(1))
                 .reset_index().sort_values("utilization_pct", ascending=False))
    line_util = line_util.merge(lines[["line_id", "stage_key"] + (["plant_id"] if "plant_id" in lines else [])],
                                on="line_id", how="left").rename(columns={"stage_key": "stage"})

    ctx.schedule_rows = schedule_rows
    ctx.order_rows = order_rows
    ctx.line_util = line_util
    ctx.util_rows = util_rows
    ctx.shortages, ctx.material_summary = (mm.shortages, mm.summary()) if mm is not None else ([], [])

    od = pd.DataFrame(order_rows)
    scheduled = od[od.status == "SCHEDULED"]
    eff_avg = round(sum(ctx.line_eff_pct.values()) / max(len(ctx.line_eff_pct), 1), 1)
    ctx.kpis = {
        "horizon_start": ctx.start.isoformat(), "horizon_start_reason": ctx.start_reason,
        "horizon_end": buckets[-1].date.isoformat(), "horizon_days": ctx.days,
        "efficiency_pct": ctx.params.get("efficiency_pct") or eff_avg,
        "line_efficiency_pct": ctx.line_eff_pct,
        "orders_total": int(len(od)), "orders_scheduled": int(len(scheduled)),
        "orders_on_time": int(od.on_time.sum()), "orders_late": int(((od.late_days > 0) & (od.status == "SCHEDULED")).sum()),
        "orders_unscheduled": int((od.status.isin(["UNSCHEDULED", "PARTIAL", "NO_LINE", "BEYOND_HORIZON", "WAITING_MATERIAL"])).sum()),
        "orders_waiting_material": int((od.status == "WAITING_MATERIAL").sum()),
        "orders_late_material": int((od.late_reason == "Material").sum()),
        "orders_late_capacity": int((od.late_reason == "Capacity").sum()),
        "orders_beyond_horizon": int((od.status == "BEYOND_HORIZON").sum()),
        "on_time_pct": pct(od.on_time.sum(), len(od)), "total_qty": round(float(od.quantity.sum()), 0),
        "avg_utilization_pct": num(line_util["utilization_pct"].mean(), 1) if not line_util.empty else None,
        "bottleneck_line": line_util.iloc[0]["line_id"] if not line_util.empty else None,
        "bottleneck_utilization_pct": num(line_util.iloc[0]["utilization_pct"], 1) if not line_util.empty else None,
        "material_short_orders": int(sum(1 for o in order_rows if o["material_status"] in ("SHORT", "DELAYED"))),
        "short_materials": int(len({s["material_id"] for s in ctx.shortages} | {m for o in order_rows for m in o["gating_materials"]})),
        "plan_finish": od.planned_finish.dropna().max() if od.planned_finish.notna().any() else None,
        "lines": int(len(lines)), "shifts_in_horizon": len(buckets),
    }
    return {
        "status": "WARNING" if (ctx.kpis["orders_late"] or ctx.kpis["orders_unscheduled"]) else "DONE",
        "summary": f"{ctx.kpis['orders_scheduled']}/{ctx.kpis['orders_total']} scheduled, {ctx.kpis['on_time_pct']}% on time, bottleneck {ctx.kpis['bottleneck_line']} ({ctx.kpis['bottleneck_utilization_pct']}%)",
        "metrics": {
            "on_time_pct": ctx.kpis["on_time_pct"],
            "orders_scheduled": ctx.kpis["orders_scheduled"],
            "orders_late": ctx.kpis["orders_late"],
            "orders_unscheduled": ctx.kpis["orders_unscheduled"],
            "bottleneck_line": ctx.kpis["bottleneck_line"],
            "bottleneck_utilization_pct": ctx.kpis["bottleneck_utilization_pct"],
        },
        "details": records(line_util),
        "warnings": [],
    }


def step_labour(ctx: PlanContext) -> dict:
    ctx.labour = _labour(ctx.schedule_rows, ctx.line_rows, ctx.buckets, ctx.used_min, ctx.cfg, ctx.start, ctx.days, ctx.caps)
    s = ctx.labour["summary"]
    short = s.get("shifts_short_of_people", 0)
    return {
        "status": "WARNING" if short else "DONE",
        "summary": f"{s.get('labour_hours', 0):,.1f} labour-hours, peak {s.get('peak_headcount', 0):.0f} people/shift, {short} short shift(s)",
        "metrics": s,
        "details": ctx.labour["by_shift"],
        "warnings": [] if ctx.caps.get("workforce") else ["Optional input 'workforce_availability' not mapped; headcount gap unavailable."],
    }


def step_exceptions(ctx: PlanContext) -> dict:
    od = pd.DataFrame(ctx.order_rows)
    ctx.recommendations = _recommendations(ctx.kpis, od, ctx.line_util, ctx.material_summary, ctx.labour)
    ctx.exceptions = build_exceptions(ctx.order_rows, ctx.material_summary, ctx.rccp_details, ctx.labour, ctx.maint_summary)
    high = sum(1 for e in ctx.exceptions if e["severity"] == "high")
    return {
        "status": "WARNING" if ctx.exceptions else "DONE",
        "summary": f"{len(ctx.exceptions)} exception(s) ({high} high severity) across supply chain, planning, workforce, maintenance",
        "metrics": {
            "total_exceptions": len(ctx.exceptions),
            "high": high,
            "medium": sum(1 for e in ctx.exceptions if e["severity"] == "medium"),
            "low": sum(1 for e in ctx.exceptions if e["severity"] == "low"),
        },
        "details": ctx.exceptions,
        "warnings": [],
    }


def build_plan_result(ctx: PlanContext) -> dict:
    """Assemble the canonical plan result dict from a completed PlanContext."""
    return {
        "kpis": ctx.kpis,
        "orders": ctx.order_rows,
        "schedule": ctx.schedule_rows,
        "line_utilization": records(ctx.line_util),
        "daily_utilization": ctx.util_rows,
        "material_shortages": ctx.shortages,
        "material_summary": ctx.material_summary,
        "rough_cut_weeks": ctx.rccp_details,
        "purchase_actions": ctx.purchase_actions,
        "exceptions": ctx.exceptions,
        "labour": ctx.labour,
        "recommendations": ctx.recommendations,
        "warnings": list(dict.fromkeys(ctx.warnings))[:30],
        "capabilities": ctx.caps,
    }


# --------------------------------------------------------------------------- main
def run_plan(params: dict | None = None) -> dict:
    params = params or {}
    base_cfg = get_settings("planning")
    cfg = base_cfg | {k: v for k, v in params.items() if v is not None and k in base_cfg}
    ctx = PlanContext(params=params, cfg=cfg)
    try:
        step_demand(ctx)
        step_rough_cut(ctx)
        step_materials(ctx)
        step_schedule(ctx)
        step_labour(ctx)
        step_exceptions(ctx)
    except ValueError as e:
        if ctx.empty_message:
            return _empty(ctx.empty_message)
        raise e
    return build_plan_result(ctx)


def _empty(msg: str) -> dict:
    return {"kpis": {"orders_total": 0}, "orders": [], "schedule": [], "line_utilization": [], "daily_utilization": [],
            "material_shortages": [], "material_summary": [], "labour": {"by_shift": [], "summary": {}},
            "recommendations": [], "warnings": [msg], "capabilities": {}}


class MaterialModel:
    """Available-to-promise model: balance(t) = stock at start + supply arrived by t - consumption committed by t."""

    def __init__(self, bom: pd.DataFrame, use_plant: bool):
        self.bom = {p: list(zip(g["material_id"], g["qty_per"].astype(float), g["scrap_factor"].astype(float)))
                    for p, g in bom.groupby("product_id")}
        self.use_plant = use_plant
        self.initial: dict = defaultdict(float)
        self.events: dict = defaultdict(list)       # key -> [(date, qty)] (+ supply, - consumption)
        self.supply_total: dict = defaultdict(float)
        self.req_total: dict = defaultdict(float)
        self.supply_info: dict = defaultdict(list)  # key -> [(date, qty, po)]
        self.shortages: list[dict] = []

    @classmethod
    def build(cls, start: dt.date, supply_mode: str, orders_have_plant: bool, caps: dict):
        bom = load_entity("bom")
        if bom.empty:
            caps["materials"] = False
            return None
        caps["materials"] = True
        bom = bom.dropna(subset=["product_id", "material_id", "qty_per"])
        if "scrap_factor" not in bom:
            bom["scrap_factor"] = 0.0
        bom["scrap_factor"] = bom["scrap_factor"].fillna(0)
        bom = bom.drop_duplicates(["product_id", "material_id"])
        inv = load_entity("inventory")
        caps["inventory"] = not inv.empty
        use_plant = orders_have_plant and (not inv.empty and "plant_id" in inv)
        mm = cls(bom, use_plant)
        if not inv.empty:
            if "snapshot_date" in inv and inv["snapshot_date"].notna().any():
                before = inv[inv["snapshot_date"] <= pd.Timestamp(start)]
                snap = before["snapshot_date"].max() if not before.empty else inv["snapshot_date"].min()
                inv = inv[inv["snapshot_date"] == snap]
                caps["inventory_snapshot"] = str(pd.Timestamp(snap).date())
            net = inv["on_hand_qty"].fillna(0)
            for c in ("allocated_qty", "blocked_qty", "hold_qty"):
                if c in inv:
                    net = net - inv[c].fillna(0)
            inv = inv.assign(net=net.clip(lower=0))
            keys = ["plant_id", "material_id"] if use_plant else ["material_id"]
            for k, v in inv.groupby(keys)["net"].sum().items():
                mm.initial[k] += float(v)
        sup = load_entity("material_supply", date_from=start)
        caps["incoming_supply"] = not sup.empty
        if not sup.empty:
            caps["supply_mode"] = supply_mode
            if "status" in sup:
                dead = {"CANCELLED", "CANCELED", "REJECTED"} if supply_mode == "full" else \
                    {"CLOSED", "RECEIVED", "CANCELLED", "CANCELED", "COMPLETE", "COMPLETED", "REJECTED"}
                sup = sup[~sup["status"].map(norm_key).isin(dead)]
            if supply_mode == "full" or "received_qty" not in sup:
                rem = sup["quantity"].fillna(0)
            else:
                rem = sup["quantity"].fillna(0) - sup["received_qty"].fillna(0)
            sup = sup.assign(rem=rem.clip(lower=0)).dropna(subset=["expected_date"])
            for _, r in sup[sup["rem"] > 0].iterrows():
                k = (r.get("plant_id"), r["material_id"]) if use_plant else r["material_id"]
                d = r["expected_date"].date()
                mm.events[k].append((d, float(r["rem"])))
                mm.supply_total[k] += float(r["rem"])
                mm.supply_info[k].append((d, float(r["rem"]), r.get("po_id")))
        for k in mm.supply_info:
            mm.supply_info[k].sort(key=lambda e: e[0])
        return mm

    def has_bom(self, product) -> bool:
        return product in self.bom

    def _key(self, plant, material):
        return (plant, material) if self.use_plant else material

    def _needs(self, plant, product, qty):
        return [(self._key(plant, m), m, qty * qp * (1 + sc)) for m, qp, sc in self.bom.get(product, [])]

    def avail_from(self, key, d: dt.date) -> float:
        """Max quantity that can be consumed on day d without breaking any later commitment."""
        ev = sorted(self.events[key])
        bal = self.initial.get(key, 0.0) + sum(q for t, q in ev if t <= d)
        low = bal
        for t, q in ev:
            if t > d:
                bal += q
                low = min(low, bal)
        return low

    def gating(self, plant, product, qty, d: dt.date) -> list[str]:
        """Materials that are not available on day d."""
        return [m for k, m, n in self._needs(plant, product, qty) if self.avail_from(k, d) + 1e-6 < n]

    def ready_date(self, plant, product, qty, earliest: dt.date, only_that_day: bool = False):
        needs = self._needs(plant, product, qty)
        cands = [earliest]
        if not only_that_day:
            cands += sorted({t for k, _, _ in needs for t, q in self.events[k] if q > 0 and t > earliest})
        for c in cands:
            if all(self.avail_from(k, c) + 1e-6 >= n for k, _, n in needs):
                return c
        return None

    def commit(self, plant, product, qty, d: dt.date, order_id, short: bool = False):
        for k, m, n in self._needs(plant, product, qty):
            if short:
                have = max(self.avail_from(k, d), 0)
                if have + 1e-6 < n:
                    nxt = next((e for e in self.supply_info.get(k, []) if e[0] > d), None)
                    self.shortages.append({
                        "material_id": m, "plant_id": k[0] if self.use_plant else None, "order_id": order_id,
                        "need_date": d.isoformat(), "required_qty": round(n, 1), "short_qty": round(n - have, 1),
                        "next_supply_date": nxt[0].isoformat() if nxt else None, "next_supply_po": nxt[2] if nxt else None})
            self.events[k].append((d, -n))
            self.req_total[k] += n

    def summary(self) -> list[dict]:
        out = []
        for k, req in self.req_total.items():
            short = sum(s["short_qty"] for s in self.shortages
                        if s["material_id"] == (k[1] if self.use_plant else k) and (not self.use_plant or s["plant_id"] == k[0]))
            out.append({"material_id": k[1] if self.use_plant else k, "plant_id": k[0] if self.use_plant else None,
                        "required_qty": round(req, 1), "available_at_start": round(self.initial.get(k, 0), 1),
                        "incoming_qty": round(self.supply_total.get(k, 0), 1), "short_qty": round(short, 1),
                        "status": "SHORT" if short > 0 else "OK"})
        out.sort(key=lambda r: (-r["short_qty"], r["material_id"]))
        return out


def _labour(schedule_rows, line_rows, buckets, used_min, cfg, start, days, caps) -> dict:
    by_shift = defaultdict(lambda: {"lines_running": 0, "headcount_required": 0.0, "labour_hours": 0.0})
    for lid, row in line_rows.items():
        crew = row.get("crew_size")
        crew = float(crew) if crew is not None and pd.notna(crew) else float(cfg["default_crew_size"])
        for b in buckets:
            u = used_min[lid][b.idx]
            if u > 0:
                k = (b.date.isoformat(), b.shift_id)
                by_shift[k]["lines_running"] += 1
                by_shift[k]["headcount_required"] += crew
                by_shift[k]["labour_hours"] += crew * u / 60
    rows = [{"date": d, "shift_id": s, **{k: round(v, 1) for k, v in vals.items()}} for (d, s), vals in sorted(by_shift.items())]
    wf = load_entity("workforce_availability", date_from=start, date_to=start + dt.timedelta(days=days))
    caps["workforce"] = not wf.empty
    if not wf.empty:
        avail = wf.groupby([wf["date"].dt.strftime("%Y-%m-%d"), "shift_id"])["available_headcount"].sum().to_dict()
        for r in rows:
            a = avail.get((r["date"], r["shift_id"]))
            r["headcount_available"] = None if a is None else float(a)
            r["gap"] = None if a is None else round(float(a) - r["headcount_required"], 1)
    total_hours = sum(r["labour_hours"] for r in rows)
    gaps = [r for r in rows if r.get("gap") is not None and r["gap"] < 0]
    return {"by_shift": rows, "summary": {"labour_hours": round(total_hours, 1),
                                          "peak_headcount": max((r["headcount_required"] for r in rows), default=0),
                                          "shifts_short_of_people": len(gaps)}}


def _recommendations(k, od: pd.DataFrame, line_util: pd.DataFrame, mat: list, labour: dict) -> list[dict]:
    recs = []
    late = od[(od.late_days > 0) & (od.status == "SCHEDULED")].sort_values("late_days", ascending=False)
    late_mat = late[late.late_reason == "Material"]
    late_cap = late[late.late_reason == "Capacity"]
    if len(late_mat) or k.get("orders_waiting_material"):
        gm = pd.Series([m for ms in od[od.material_status == "DELAYED"].gating_materials for m in ms]).value_counts()
        top = ", ".join(f"{m} ({n} orders)" for m, n in gm.head(4).items())
        recs.append({"severity": "high", "title": f"{len(late_mat) + k.get('orders_waiting_material', 0)} orders are late because material arrives too late",
                     "detail": f"Gating materials: {top}. Ask supply chain to expedite the next purchase orders "
                               f"(see Material shortages / gating materials), or re-allocate stock between plants."})
    if len(late_cap):
        recs.append({"severity": "high", "title": f"{len(late_cap)} orders are late because of capacity",
                     "detail": f"Worst: {', '.join(late_cap.head(3).order_id)}. Add overtime / a shift on "
                               f"{k.get('bottleneck_line')} (bottleneck {k.get('bottleneck_utilization_pct')}%) or re-negotiate due dates."})
    cap_short = k.get("orders_unscheduled", 0) - k.get("orders_beyond_horizon", 0) - k.get("orders_waiting_material", 0)
    if cap_short > 0:
        recs.append({"severity": "high", "title": f"{cap_short} orders do not fit the available capacity",
                     "detail": "Extend the horizon, add shifts / overtime, or raise efficiency (only if realistic)."})
    if k.get("orders_beyond_horizon"):
        recs.append({"severity": "low", "title": f"{k['orders_beyond_horizon']} orders are released after the horizon",
                     "detail": "They will be planned in a later run (or increase horizon days)."})
    short = [m for m in mat if m["status"] == "SHORT"]
    if short:
        recs.append({"severity": "high", "title": f"{len(short)} materials are short",
                     "detail": "Expedite: " + ", ".join(f"{m['material_id']} ({m['short_qty']:,.0f})" for m in short[:4])})
    if not line_util.empty:
        low = line_util[line_util.utilization_pct < 50]
        if not low.empty:
            recs.append({"severity": "medium", "title": f"Under-used lines: {', '.join(low.line_id)}",
                         "detail": "Pull orders forward from bottleneck lines or plan maintenance / training in the free time."})
    if labour["summary"].get("shifts_short_of_people"):
        recs.append({"severity": "medium", "title": f"{labour['summary']['shifts_short_of_people']} shifts lack people",
                     "detail": "Share labour requirements with the workforce team (GET /api/integration/plan/labour)."})
    if not recs:
        recs.append({"severity": "low", "title": "Plan is feasible", "detail": "All orders scheduled on time with available material."})
    return recs
