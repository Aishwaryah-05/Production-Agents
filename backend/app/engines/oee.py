"""
OEE Performance engine.

OEE = Availability x Performance x Quality, always computed from raw actuals so it works
with any MES feed. Planned production time comes from (in order of preference):
  1. production_actuals.planned_minutes
  2. shift calendar (shift length - breaks) per line/date/shift
  3. number of records x record_minutes (Settings)
Performance basis: ideal rate (line capacity or product cycle time) -> else target scaled to run time.
Aggregations are time-weighted (sum of minutes), never averages of percentages.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
from sqlalchemy import text

from ..core.config import T
from ..core.database import engine
from ..data.repository import is_mapped, load_entity
from ..services.settings_service import get_settings
from .common import norm_key, num, pct, records
from .monitoring import _filter, resolve_window


def _calendar_minutes(start, end) -> dict:
    cal = load_entity("shift_calendar", start, end)
    if cal.empty:
        return {}
    out = {}
    for _, r in cal.iterrows():
        if "is_working_day" in r and pd.notna(r["is_working_day"]) and not bool(r["is_working_day"]):
            continue
        brk = float(r["break_minutes"]) if pd.notna(r.get("break_minutes")) else 0.0
        if pd.notna(r.get("shift_start")) and pd.notna(r.get("shift_end")):
            gross = (pd.Timestamp(r["shift_end"]) - pd.Timestamp(r["shift_start"])).total_seconds() / 60
            if gross <= 0:
                gross += 1440
        elif pd.notna(r.get("planned_minutes")):
            gross = float(r["planned_minutes"])
        else:
            continue
        out[(r["date"].normalize(), str(r["shift_id"]))] = max(gross - brk, 0)
    return out


def build_base(start, end, line_id=None, plant_id=None) -> tuple[pd.DataFrame, dict, list[str]]:
    cfg = get_settings("oee")
    warnings, meta = [], {}
    act = _filter(load_entity("production_actuals", start, end, required=True), line_id, plant_id)
    if act.empty:
        return act, meta, ["No production actuals in this window."]
    for c in ("actual_qty", "good_qty", "reject_qty", "target_qty", "downtime_min", "rework_qty"):
        if c in act:
            act[c] = act[c].fillna(0)
    if "good_qty" not in act:
        if "reject_qty" in act:
            act["good_qty"] = act["actual_qty"] - act["reject_qty"]
        else:
            act["good_qty"] = act["actual_qty"]
            warnings.append("No good/reject quantity mapped: Quality assumed 100%.")
    has_shift = "shift_id" in act
    if not has_shift:
        act["shift_id"] = "DAY"
    if "product_id" not in act:
        act["product_id"] = "ALL"
    act["n"] = 1
    keys = ["date", "line_id", "shift_id"]
    g = act.groupby(keys + ["product_id"], dropna=False).agg(
        actual=("actual_qty", "sum"), good=("good_qty", "sum"),
        target=("target_qty", "sum") if "target_qty" in act else ("n", lambda s: np.nan),
        downtime=("downtime_min", "sum") if "downtime_min" in act else ("n", lambda s: 0.0),
        planned_src=("planned_minutes", "sum") if "planned_minutes" in act else ("n", lambda s: np.nan),
        n=("n", "sum"),
    ).reset_index()

    # ---- planned time per (date, line, shift) then apportion to products by output share
    cal = _calendar_minutes(start, end) if has_shift else {}
    grp = g.groupby(keys)
    g["share"] = (g["actual"] / grp["actual"].transform("sum").replace(0, np.nan)).fillna(1 / grp["actual"].transform("count"))
    if "planned_minutes" in act and g["planned_src"].notna().any():
        g["planned"] = g["planned_src"]
        meta["planned_time_source"] = "production_actuals.planned_minutes"
    elif cal:
        slot = g.apply(lambda r: cal.get((r["date"], str(r["shift_id"]))), axis=1).astype(float)
        fallback = grp["n"].transform("sum") * cfg["record_minutes"]
        g["planned"] = slot.fillna(fallback) * g["share"]
        meta["planned_time_source"] = "shift_calendar (shift length - breaks)"
    else:
        g["planned"] = grp["n"].transform("sum") * cfg["record_minutes"] * g["share"]
        meta["planned_time_source"] = f"records x {cfg['record_minutes']} min"

    # ---- downtime: actuals or events
    if "downtime_min" not in act and is_mapped("downtime_events"):
        ev = _filter(load_entity("downtime_events", start, end), line_id, plant_id)
        if not ev.empty and "line_id" in ev:
            ev["date"] = ev["start_ts"].dt.normalize()
            dmap = ev.groupby(["date", "line_id"])["duration_min"].sum()
            day_share = g["planned"] / g.groupby(["date", "line_id"])["planned"].transform("sum")
            g["downtime"] = [dmap.get((d, lid), 0) for d, lid in zip(g["date"], g["line_id"])] * day_share
            meta["downtime_source"] = "downtime_events"
    else:
        meta["downtime_source"] = "production_actuals.downtime_min" if "downtime_min" in act else "none"
        if "downtime_min" not in act:
            warnings.append("No downtime data mapped: Availability assumed 100%.")
    g["downtime"] = g[["downtime", "planned"]].min(axis=1).fillna(0)
    g["run"] = (g["planned"] - g["downtime"]).clip(lower=0)

    # ---- ideal production minutes (performance)
    basis = cfg["performance_basis"]
    lines = load_entity("lines")
    products = load_entity("products")
    line_rate = lines.set_index("line_id")["capacity_per_hour"].dropna().to_dict() if (not lines.empty and "capacity_per_hour" in lines) else {}
    prod_ct = products.set_index("product_id")["cycle_time_sec"].dropna().to_dict() if (not products.empty and "cycle_time_sec" in products) else {}
    can_ideal = bool(line_rate or prod_ct)
    if basis == "ideal_rate" or (basis == "auto" and can_ideal):
        def ideal(r):
            rate = line_rate.get(r["line_id"])
            if rate:
                return r["actual"] / (rate / 60)
            ct = prod_ct.get(r["product_id"])
            return r["actual"] * ct / 60 if ct else np.nan
        g["ideal"] = g.apply(ideal, axis=1)
        meta["performance_basis"] = "ideal rate (line capacity / product cycle time)"
        if g["ideal"].isna().any():
            g["ideal"] = g["ideal"].fillna(g["run"] * g["actual"] / g["target"].replace(0, np.nan) * g["planned"] / g["run"].replace(0, np.nan))
    elif g["target"].notna().any():
        # target is for planned time -> scale to run time so downtime is not double counted
        g["ideal"] = g["actual"] / g["target"].replace(0, np.nan) * g["planned"]
        meta["performance_basis"] = "target quantity (scaled to run time)"
    else:
        g["ideal"] = g["run"]
        meta["performance_basis"] = "none (performance assumed 100%)"
        warnings.append("No ideal rate or target: Performance assumed 100%.")
    g["ideal"] = g["ideal"].fillna(g["run"])
    over = (g["ideal"] > g["run"] * 1.001).sum()
    if over:
        warnings.append(f"{int(over)} records ran faster than the ideal rate; performance capped at 100% (check rated capacity).")
    g["ideal"] = np.minimum(g["ideal"], g["run"])
    g["reject"] = (g["actual"] - g["good"]).clip(lower=0)
    return g, meta, warnings


def _ratios(df: pd.DataFrame) -> dict:
    P, D, R, I = (df[c].sum() for c in ("planned", "downtime", "run", "ideal"))
    A_, G = df["actual"].sum(), df["good"].sum()
    a = R / P if P else None
    p = I / R if R else None
    qy = G / A_ if A_ else None
    o = a * p * qy if None not in (a, p, qy) else None
    r = lambda v: None if v is None or pd.isna(v) else round(100 * float(v), 1)  # noqa: E731
    return {"oee_pct": r(o), "availability_pct": r(a), "performance_pct": r(p), "quality_pct": r(qy),
            "planned_min": num(P, 0), "downtime_min": num(D, 0), "run_min": num(R, 0),
            "actual_qty": num(A_, 0), "good_qty": num(G, 0), "reject_qty": num(A_ - G, 0)}


def _by(df: pd.DataFrame, keys: list[str]) -> list[dict]:
    rows = []
    for k, grp in df.groupby(keys, dropna=False):
        k = k if isinstance(k, tuple) else (k,)
        rows.append({**{kk: (v.date().isoformat() if isinstance(v, pd.Timestamp) else v) for kk, v in zip(keys, k)},
                     **_ratios(grp)})
    return rows


def classify(oee, cfg) -> str:
    if oee is None:
        return "n/a"
    return "WORLD_CLASS" if oee >= cfg["world_class_pct"] else "ON_TARGET" if oee >= cfg["target_pct"] \
        else "BELOW_TARGET" if oee >= cfg["low_pct"] else "CRITICAL"


def oee_summary(date_from=None, date_to=None, line_id=None, plant_id=None, shift_id=None) -> dict:
    cfg = get_settings("oee")
    start, end = resolve_window("production_actuals", date_from, date_to, int(cfg["default_days"]))
    base, meta, warnings = build_base(start, end, line_id, plant_id)
    if shift_id and not base.empty:
        # Filter after the base is built, so downtime events are still apportioned across all shifts of a day.
        base = base[base["shift_id"].astype(str) == str(shift_id)]
        if base.empty:
            warnings = warnings + [f"No production actuals for shift {shift_id} in this window."]
    rng = {"from": start.isoformat(), "to": end.isoformat()}
    if base.empty:
        return {"range": rng, "overall": {}, "warnings": warnings, "meta": meta}
    overall = _ratios(base)
    overall["class"] = classify(overall["oee_pct"], cfg)
    by_line = _by(base, ["line_id"])
    for r in by_line:
        r["class"] = classify(r["oee_pct"], cfg)
        if r["oee_pct"] and r["oee_pct"] < cfg["target_pct"]:
            r["gap_to_target_pts"] = round(cfg["target_pct"] - r["oee_pct"], 1)
            r["extra_units_at_target"] = round(r["good_qty"] * (cfg["target_pct"] / r["oee_pct"] - 1))
    by_shift = _by(base, ["shift_id"])
    by_product = _by(base, ["product_id"]) if base["product_id"].nunique() > 1 or base["product_id"].iloc[0] != "ALL" else []
    trend = _by(base, ["date"])
    trend_line = _by(base, ["date", "line_id"])
    heat = _by(base, ["line_id", "shift_id"])

    # ---- loss waterfall (minutes)
    P, D, R, I = (float(base[c].sum()) for c in ("planned", "downtime", "run", "ideal"))
    A_, G = float(base["actual"].sum()), float(base["good"].sum())
    q_loss = I * (1 - G / A_) if A_ else 0
    waterfall = [
        {"step": "Planned time", "minutes": round(P)},
        {"step": "Availability loss", "minutes": -round(D)},
        {"step": "Performance loss", "minutes": -round(R - I)},
        {"step": "Quality loss", "minutes": -round(q_loss)},
        {"step": "Fully productive", "minutes": round(I - q_loss)},
    ]

    # ---- six big losses
    cats = cfg["loss_categories"]

    def categorize(reason: str) -> str:
        k = norm_key(reason)
        for cat, kws in cats.items():
            if any(kw in k for kw in kws):
                return cat
        return "Other Stops"

    # Prefer reasons from actuals (same source as Availability); else downtime events.
    reason_min = {}
    act = _filter(load_entity("production_actuals", start, end), line_id, plant_id, shift_id)
    if "downtime_reason" in act and "downtime_min" in act:
        a = act[(act["downtime_min"] > 0) & (act["downtime_reason"].map(norm_key) != "NONE")]
        reason_min = a.groupby("downtime_reason")["downtime_min"].sum().to_dict()
        meta["reasons_source"] = "production_actuals"
    if not reason_min and is_mapped("downtime_events"):
        ev = _filter(load_entity("downtime_events", start, end), line_id, plant_id, shift_id)
        if not ev.empty and "reason" in ev:
            ev = ev[ev["reason"].map(norm_key) != "NONE"]
            reason_min = ev.groupby("reason")["duration_min"].sum().to_dict()
            meta["reasons_source"] = "downtime_events"
    big = {}
    for reason, m in reason_min.items():
        big[categorize(reason)] = big.get(categorize(reason), 0) + float(m)
    six = [{"category": k, "group": "Availability", "minutes": round(v)} for k, v in big.items()]
    six += [{"category": "Reduced Speed", "group": "Performance", "minutes": round(R - I)},
            {"category": "Defects & Rework", "group": "Quality", "minutes": round(q_loss)}]
    six.sort(key=lambda r: -r["minutes"])
    reasons = sorted([{"reason": k, "category": categorize(k), "minutes": round(float(v))} for k, v in reason_min.items()],
                     key=lambda r: -r["minutes"])

    # ---- machine reliability
    reliability = []
    if is_mapped("downtime_events"):
        ev = _filter(load_entity("downtime_events", start, end), line_id, plant_id, shift_id)
        if not ev.empty and "machine_id" in ev:
            ev = ev[ev["duration_min"] > 0]
            if "reason" in ev:
                ev = ev[ev["reason"].map(norm_key) != "NONE"]
            span_min = ((end - start).days + 1) * 1440
            for mid, g in ev.groupby("machine_id"):
                stops, tot = len(g), float(g["duration_min"].sum())
                reliability.append({"machine_id": mid, "line_id": g["line_id"].iloc[0] if "line_id" in g else None,
                                    "stops": stops, "downtime_min": round(tot),
                                    "mttr_min": round(tot / stops, 1), "mtbf_hours": round((span_min - tot) / stops / 60, 1)})
            reliability.sort(key=lambda r: -r["downtime_min"])

    # ---- insights (deterministic)
    insights = []
    comps = {k: overall[k] for k in ("availability_pct", "performance_pct", "quality_pct") if overall[k] is not None}
    if comps:
        worst = min(comps, key=comps.get)
        insights.append(f"Biggest OEE lever is {worst.replace('_pct', '').title()} at {comps[worst]}%.")
    if by_line:
        lo = min((r for r in by_line if r["oee_pct"] is not None), key=lambda r: r["oee_pct"], default=None)
        hi = max((r for r in by_line if r["oee_pct"] is not None), key=lambda r: r["oee_pct"], default=None)
        if lo and hi and lo is not hi:
            insights.append(f"{lo['line_id']} has the lowest OEE ({lo['oee_pct']}%) vs best {hi['line_id']} ({hi['oee_pct']}%).")
    if six:
        insights.append(f"Top loss: {six[0]['category']} ({six[0]['minutes']:,} min).")
    if reasons:
        insights.append(f"Top downtime reason: {reasons[0]['reason']} ({reasons[0]['minutes']:,} min).")
    if len(trend) >= 4:
        half = len(trend) // 2
        f = np.nanmean([t["oee_pct"] for t in trend[:half] if t["oee_pct"] is not None])
        s = np.nanmean([t["oee_pct"] for t in trend[half:] if t["oee_pct"] is not None])
        insights.append(f"OEE trend is {'improving' if s > f + 0.5 else 'declining' if s < f - 0.5 else 'flat'} "
                        f"({f:.1f}% -> {s:.1f}%).")

    return {"range": rng, "overall": overall, "benchmarks": {k: cfg[k] for k in ("world_class_pct", "target_pct", "low_pct")},
            "by_line": by_line, "by_shift": by_shift, "by_product": by_product, "trend": trend,
            "trend_by_line": trend_line, "heatmap_line_shift": heat, "waterfall": waterfall,
            "six_big_losses": six, "downtime_reasons": reasons, "reliability": reliability,
            "insights": insights, "meta": meta, "warnings": warnings}


def publish_daily(date_from=None, date_to=None) -> int:
    """Write daily line OEE to a shared table so other teams can read it from Neon."""
    cfg = get_settings("oee")
    start, end = resolve_window("production_actuals", date_from, date_to, int(cfg["default_days"]))
    base, _, _ = build_base(start, end)
    if base.empty:
        return 0
    df = pd.DataFrame(_by(base, ["date", "line_id"]))
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["published_at"] = dt.datetime.utcnow()
    tbl = T("out_oee_daily")
    with engine.begin() as conn:
        conn.execute(text(f'CREATE TABLE IF NOT EXISTS "{tbl}" (date date, line_id text, oee_pct float, availability_pct float, '
                          'performance_pct float, quality_pct float, planned_min float, downtime_min float, run_min float, '
                          'actual_qty float, good_qty float, reject_qty float, published_at timestamp)'))
        conn.execute(text(f'DELETE FROM "{tbl}" WHERE date BETWEEN :a AND :b'), {"a": start, "b": end})
    df.to_sql(tbl, engine, if_exists="append", index=False)
    return len(df)
