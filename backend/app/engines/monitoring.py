"""
Production Monitoring engine: plan vs actual, losses, machine health, order progress, alerts.
Only `production_actuals` is required; every other entity enriches the result when mapped.
"""
from __future__ import annotations

import datetime as dt
import hashlib

import numpy as np
import pandas as pd

from ..core.database import AlertAck, SessionLocal
from ..data.repository import date_bounds, is_mapped, load_entity
from ..services.settings_service import get_settings
from .common import norm_key, num, pct, records


def resolve_window(entity: str, date_from, date_to, default_days: int):
    if date_from and date_to:
        return pd.Timestamp(date_from).date(), pd.Timestamp(date_to).date()
    _, hi = date_bounds(entity)
    end = pd.Timestamp(date_to).date() if date_to else (pd.Timestamp(hi).date() if hi else dt.date.today())
    start = pd.Timestamp(date_from).date() if date_from else end - dt.timedelta(days=default_days - 1)
    return start, end


def _filter(df: pd.DataFrame, line_id=None, plant_id=None, shift_id=None) -> pd.DataFrame:
    """Narrow a frame to one line / plant / shift. A filter is skipped when the frame has no such column."""
    if df.empty:
        return df
    if line_id and "line_id" in df:
        df = df[df["line_id"] == line_id]
    if plant_id and "plant_id" in df:
        df = df[df["plant_id"] == plant_id]
    if shift_id and "shift_id" in df:
        df = df[df["shift_id"].astype(str) == str(shift_id)]
    return df


def _agg(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    cols = [c for c in ("target_qty", "actual_qty", "good_qty", "reject_qty", "rework_qty", "downtime_min") if c in df]
    g = df.groupby(keys, dropna=False)[cols].sum().reset_index() if keys else df[cols].sum().to_frame().T
    if "target_qty" in g:
        g["attainment_pct"] = (100 * g["actual_qty"] / g["target_qty"].replace(0, np.nan)).round(1)
    if "good_qty" in g:
        g["yield_pct"] = (100 * g["good_qty"] / g["actual_qty"].replace(0, np.nan)).round(1)
    if "reject_qty" in g:
        g["scrap_pct"] = (100 * g["reject_qty"] / g["actual_qty"].replace(0, np.nan)).round(2)
    return g


def _kpis(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    s = lambda c: float(df[c].sum()) if c in df else None  # noqa: E731
    return {
        "target_qty": s("target_qty"), "actual_qty": s("actual_qty"), "good_qty": s("good_qty"),
        "reject_qty": s("reject_qty"), "rework_qty": s("rework_qty"), "downtime_min": s("downtime_min"),
        "attainment_pct": pct(s("actual_qty"), s("target_qty")) if "target_qty" in df else None,
        "yield_pct": pct(s("good_qty"), s("actual_qty")) if "good_qty" in df else None,
        "scrap_pct": pct(s("reject_qty"), s("actual_qty"), 2) if "reject_qty" in df else None,
    }


def _aid(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def monitoring_summary(date_from=None, date_to=None, line_id=None, plant_id=None, shift_id=None) -> dict:
    cfg = get_settings("monitoring")
    start, end = resolve_window("production_actuals", date_from, date_to, int(cfg["default_days"]))
    span = (end - start).days + 1
    act_all = _filter(load_entity("production_actuals", start - dt.timedelta(days=span), end, required=True),
                      line_id, plant_id, shift_id)
    caps, alerts, warnings = {}, [], []
    if act_all.empty:
        return {"range": {"from": start.isoformat(), "to": end.isoformat()}, "kpis": {}, "warnings":
                ["No production actuals in this window."], "alerts": [], "capabilities": caps}
    act = act_all[act_all["date"] >= pd.Timestamp(start)]
    prev = act_all[act_all["date"] < pd.Timestamp(start)]
    kpis = _kpis(act)
    prev_k = _kpis(prev)
    deltas = {k: (round(kpis[k] - prev_k[k], 2) if kpis.get(k) is not None and prev_k.get(k) is not None else None)
              for k in ("attainment_pct", "yield_pct", "scrap_pct", "actual_qty", "downtime_min")}

    trend = _agg(act, ["date"]).sort_values("date")
    by_line = _agg(act, ["line_id"]).sort_values("line_id")
    has_shift = "shift_id" in act
    by_line_shift = _agg(act, ["line_id", "shift_id"]) if has_shift else pd.DataFrame()
    trend_line = _agg(act, ["date", "line_id"]).sort_values("date")
    last_day = act["date"].max()
    latest = _agg(act[act["date"] == last_day], ["line_id", "shift_id"] if has_shift else ["line_id"])
    hourly = pd.DataFrame()
    if "timestamp" in act and act["timestamp"].notna().any():
        ld = act[act["date"] == last_day].copy()
        ld["hour"] = ld["timestamp"].dt.hour
        hourly = _agg(ld, ["hour"]).sort_values("hour")
    by_product = _agg(act, ["product_id"]) if "product_id" in act else pd.DataFrame()

    # ---------------- alerts from production
    if has_shift and "target_qty" in act:
        for _, r in latest.iterrows():
            if r.get("attainment_pct") is not None and pd.notna(r["attainment_pct"]) and r["attainment_pct"] < cfg["attainment_alert_pct"]:
                alerts.append(_alert("high" if r["attainment_pct"] < cfg["attainment_alert_pct"] - 10 else "medium",
                                     "ATTAINMENT", r["line_id"], last_day,
                                     f"{r['line_id']} shift {r.get('shift_id')} at {r['attainment_pct']}% of target",
                                     r["attainment_pct"], cfg["attainment_alert_pct"]))
    if "reject_qty" in act:
        for _, r in latest.iterrows():
            if pd.notna(r.get("scrap_pct")) and r["scrap_pct"] > cfg["scrap_alert_pct"]:
                alerts.append(_alert("medium", "SCRAP", r["line_id"], last_day,
                                     f"{r['line_id']} scrap {r['scrap_pct']}% (shift {r.get('shift_id', '-')})",
                                     r["scrap_pct"], cfg["scrap_alert_pct"]))
    if "downtime_min" in act:
        for _, r in latest.iterrows():
            if r["downtime_min"] > cfg["downtime_alert_min_per_shift"]:
                alerts.append(_alert("medium", "DOWNTIME", r["line_id"], last_day,
                                     f"{r['line_id']} lost {r['downtime_min']:.0f} min (shift {r.get('shift_id', '-')})",
                                     r["downtime_min"], cfg["downtime_alert_min_per_shift"]))

    # ---------------- downtime
    downtime = _downtime(act, start, end, line_id, plant_id, cfg, alerts, caps, shift_id)
    if shift_id and downtime.get("source") == "downtime_events" and not downtime.get("by_shift"):
        warnings.append("Downtime events carry no shift, so downtime reasons cover all shifts.")
    # ---------------- machines
    machines = _machines(start, end, line_id, cfg, alerts, caps)
    # ---------------- quality
    quality = _quality(start, end, line_id, caps)
    # ---------------- orders
    orders = _order_progress(end, cfg, alerts, caps)

    _merge_acks(alerts)
    sev = {"high": 0, "medium": 1, "low": 2}
    alerts.sort(key=lambda a: a["date"] or "", reverse=True)
    alerts.sort(key=lambda a: (a["acknowledged"], sev.get(a["severity"], 3)))
    return {
        "range": {"from": start.isoformat(), "to": end.isoformat(), "days": span, "last_day": last_day.date().isoformat()},
        "kpis": kpis, "previous_kpis": prev_k, "deltas": deltas,
        "trend": records(trend), "trend_by_line": records(trend_line), "by_line": records(by_line),
        "by_line_shift": records(by_line_shift), "latest_day": records(latest), "hourly_last_day": records(hourly),
        "by_product": records(by_product), "downtime": downtime, "machines": machines, "quality": quality,
        "orders": orders, "alerts": alerts[:200],
        "alert_counts": {s: sum(1 for a in alerts if a["severity"] == s and not a["acknowledged"]) for s in sev},
        "warnings": warnings, "capabilities": caps,
    }


def _alert(severity, type_, entity, date, message, value=None, threshold=None) -> dict:
    d = pd.Timestamp(date).date().isoformat() if date is not None and not pd.isna(date) else None
    return {"id": _aid(type_, entity, d, message), "severity": severity, "type": type_, "entity": str(entity),
            "date": d, "message": message, "value": num(value), "threshold": num(threshold), "acknowledged": False}


def _merge_acks(alerts):
    if not alerts:
        return
    with SessionLocal() as s:
        acked = {a.alert_id for a in s.query(AlertAck).filter(AlertAck.alert_id.in_([a["id"] for a in alerts])).all()}
    for a in alerts:
        a["acknowledged"] = a["id"] in acked


def _downtime(act, start, end, line_id, plant_id, cfg, alerts, caps, shift_id=None) -> dict:
    out = {"pareto": [], "open_events": [], "source": None}
    ev = _filter(load_entity("downtime_events", start, end), line_id, plant_id, shift_id) if is_mapped("downtime_events") else pd.DataFrame()
    if not ev.empty:
        out["by_shift"] = "shift_id" in ev
        caps["downtime_events"] = True
        out["source"] = "downtime_events"
        ev = ev[ev["duration_min"].fillna(0) > 0]
        if "reason" in ev:
            ev = ev[ev["reason"].map(norm_key) != "NONE"]
            p = ev.groupby("reason")["duration_min"].agg(["sum", "count"]).reset_index()
            p.columns = ["reason", "minutes", "events"]
            out["pareto"] = records(p.sort_values("minutes", ascending=False))
        if "status" in ev:
            op = ev[ev["status"].map(norm_key).isin({"OPEN", "IN_PROGRESS", "ACTIVE"})].sort_values("duration_min", ascending=False)
            out["open_events"] = records(op, 50)
            out["open_count"] = int(len(op))
        long = ev[ev["duration_min"] >= cfg["long_downtime_event_min"]].sort_values("start_ts", ascending=False).head(15)
        for _, r in long.iterrows():
            ent = r.get("machine_id") if pd.notna(r.get("machine_id", None)) else r.get("line_id")
            alerts.append(_alert("high", "LONG_STOP", ent, r["start_ts"],
                                 f"{ent}: {r['duration_min']:.0f} min stop ({r.get('reason', 'n/a')})",
                                 r["duration_min"], cfg["long_downtime_event_min"]))
    elif "downtime_reason" in act and "downtime_min" in act:
        out["source"] = "production_actuals"
        d = act[(act["downtime_min"] > 0) & (act["downtime_reason"].map(norm_key) != "NONE")]
        p = d.groupby("downtime_reason")["downtime_min"].agg(["sum", "count"]).reset_index()
        p.columns = ["reason", "minutes", "events"]
        out["pareto"] = records(p.sort_values("minutes", ascending=False))
    total = sum(r["minutes"] for r in out["pareto"]) or 0
    cum = 0
    for r in out["pareto"]:
        cum += r["minutes"]
        r["cum_pct"] = pct(cum, total)
    return out


def _machines(start, end, line_id, cfg, alerts, caps) -> list[dict]:
    if not is_mapped("machine_telemetry"):
        return []
    tel = load_entity("machine_telemetry", start, end)
    tel = _filter(tel, line_id)
    if tel.empty:
        return []
    caps["telemetry"] = True
    sensors = [c for c in ("temperature", "vibration", "current", "pressure") if c in tel]
    z = cfg["telemetry_zscore"]
    if sensors:
        g = tel.groupby("machine_id")[sensors]
        zs = ((tel[sensors] - g.transform("mean")) / g.transform("std").replace(0, np.nan)).abs()
        tel["z_anomaly"] = (zs > z).any(axis=1)
    else:
        tel["z_anomaly"] = False
    tel["anomaly"] = tel["z_anomaly"] | (tel["is_anomaly"] if "is_anomaly" in tel else False)
    tel = tel.sort_values("timestamp")
    rows = []
    for mid, g in tel.groupby("machine_id"):
        last = g.iloc[-1]
        r = {"machine_id": mid, "line_id": last.get("line_id"), "readings": int(len(g)),
             "anomalies": int(g["anomaly"].sum()), "anomaly_rate_pct": pct(g["anomaly"].sum(), len(g)),
             "last_seen": last["timestamp"].isoformat(), "last_state": last.get("state")}
        for s in sensors:
            r[f"avg_{s}"] = num(g[s].mean())
            r[f"max_{s}"] = num(g[s].max())
        if "state" in g:
            st = g["state"].map(norm_key)
            r["running_pct"] = pct((st == "RUNNING").sum(), len(g))
            r["down_pct"] = pct((st == "DOWN").sum(), len(g))
        if "alarm_code" in g:
            r["alarms"] = int((g["alarm_code"].fillna("NONE").map(norm_key) != "NONE").sum())
        recent = g[g["timestamp"] >= g["timestamp"].max() - pd.Timedelta(hours=24)]
        r["anomalies_24h"] = int(recent["anomaly"].sum())
        r["health"] = "CRITICAL" if r["anomalies_24h"] >= 3 or norm_key(r["last_state"]) == "DOWN" else \
            "WARNING" if r["anomalies_24h"] >= 1 or (r.get("down_pct") or 0) > 15 else "OK"
        if r["health"] != "OK":
            alerts.append(_alert("high" if r["health"] == "CRITICAL" else "low", "MACHINE", mid, last["timestamp"],
                                 f"{mid}: {r['anomalies_24h']} anomalies in last 24h, state {r['last_state']}",
                                 r["anomalies_24h"], 1))
        rows.append(r)
    rows.sort(key=lambda r: ({"CRITICAL": 0, "WARNING": 1, "OK": 2}[r["health"]], -r["anomalies"]))
    return rows


def machine_floor(line_id=None, plant_id=None) -> dict:
    """Live view of every machine and line, as of the latest data available.

    Machines: state, health and sensors from telemetry (last 24 h of readings), stops and downtime
    from downtime events (last 24 h and last 7 days). Lines: output, actual vs ideal speed from the
    OEE engine for the latest production day. All figures are deterministic."""
    from .oee import oee_summary  # local import: oee imports this module

    cfg = get_settings("monitoring")
    caps: dict = {}
    alerts: list = []
    out: dict = {"as_of": None, "machines": [], "lines": [], "counts": {"OK": 0, "WARNING": 0, "CRITICAL": 0},
                 "capabilities": caps, "warnings": []}

    # ---- machines from telemetry
    _, tel_hi = date_bounds("machine_telemetry") if is_mapped("machine_telemetry") else (None, None)
    if tel_hi:
        end = pd.Timestamp(tel_hi).date()
        machines = _machines(end - dt.timedelta(days=1), end, line_id, cfg, alerts, caps)
        out["as_of"] = max((m["last_seen"] for m in machines), default=None)
    else:
        machines = []
        out["warnings"].append("Map machine telemetry to see machine state and sensors.")

    # ---- downtime per machine (events)
    stops: dict = {}
    if is_mapped("downtime_events"):
        _, ev_hi = date_bounds("downtime_events")
        if ev_hi:
            ev_end = pd.Timestamp(ev_hi)
            ev = _filter(load_entity("downtime_events", (ev_end - pd.Timedelta(days=6)).date(), ev_end.date()), line_id, plant_id)
            if not ev.empty and "machine_id" in ev:
                ev = ev[ev["duration_min"].fillna(0) > 0]
                if "reason" in ev:
                    ev = ev[ev["reason"].map(norm_key) != "NONE"]
                last_day = ev["start_ts"].max() - pd.Timedelta(hours=24)
                for mid, g in ev.sort_values("start_ts").groupby("machine_id"):
                    d24 = g[g["start_ts"] >= last_day]
                    last = g.iloc[-1]
                    stops[mid] = {
                        "stops_24h": int(len(d24)), "downtime_24h_min": round(float(d24["duration_min"].sum())),
                        "stops_7d": int(len(g)), "downtime_7d_min": round(float(g["duration_min"].sum())),
                        "last_stop_reason": last.get("reason"), "last_stop_at": last["start_ts"].isoformat(),
                        "line_id": last.get("line_id"),
                    }
    names = {}
    if is_mapped("machines"):
        mm = load_entity("machines")
        if not mm.empty:
            for _, r in mm.iterrows():
                names[r["machine_id"]] = {k: r.get(k) for k in ("machine_name", "line_id", "criticality") if k in mm}

    seen = set()
    for m in machines:
        m.update(stops.get(m["machine_id"], {}))
        m.update({k: v for k, v in names.get(m["machine_id"], {}).items() if v is not None and k != "line_id"})
        seen.add(m["machine_id"])
    for mid, s in stops.items():   # machines with stops but no telemetry
        if mid not in seen and (not line_id or s.get("line_id") == line_id):
            machines.append({"machine_id": mid, "health": "WARNING" if s["stops_24h"] else "OK", **s,
                             **{k: v for k, v in names.get(mid, {}).items() if v is not None}})
    for m in machines:
        out["counts"][m["health"]] = out["counts"].get(m["health"], 0) + 1
    out["machines"] = machines

    # ---- line speed for the latest production day
    if is_mapped("production_actuals"):
        _, act_hi = date_bounds("production_actuals")
        if act_hi:
            day = pd.Timestamp(act_hi).date()
            o = oee_summary(day, day, line_id, plant_id)
            for r in o.get("by_line", []):
                run = r.get("run_min") or 0
                rate = round(r["actual_qty"] / run * 60, 1) if run and r.get("actual_qty") is not None else None
                perf = r.get("performance_pct")
                out["lines"].append({
                    "line_id": r["line_id"], "date": day.isoformat(), "actual_qty": r.get("actual_qty"),
                    "actual_rate_per_h": rate,
                    "ideal_rate_per_h": round(rate / (perf / 100), 1) if rate and perf else None,
                    "speed_pct": perf, "availability_pct": r.get("availability_pct"), "oee_pct": r.get("oee_pct"),
                    "downtime_min": r.get("downtime_min"), "class": r.get("class"),
                })
    out["alerts"] = alerts
    return out


def _quality(start, end, line_id, caps) -> dict:
    if not is_mapped("quality_inspections"):
        return {}
    qi = _filter(load_entity("quality_inspections", start, end), line_id)
    if qi.empty:
        return {}
    caps["quality"] = True
    qi["pass"] = qi["result"].map(norm_key).isin({"PASS", "OK", "ACCEPT", "ACCEPTED", "GOOD"})
    out = {"inspections": int(len(qi)), "pass_rate_pct": pct(qi["pass"].sum(), len(qi))}
    if "line_id" in qi:
        bl = qi.groupby("line_id")["pass"].agg(["sum", "count"]).reset_index()
        out["by_line"] = [{"line_id": r.line_id, "inspections": int(r["count"]), "pass_rate_pct": pct(r["sum"], r["count"])}
                          for _, r in bl.iterrows()]
    if "defect_code" in qi:
        d = qi[~qi["pass"] & (qi["defect_code"].fillna("NONE").map(norm_key) != "NONE")]
        out["top_defects"] = [{"defect_code": k, "count": int(v)} for k, v in d["defect_code"].value_counts().head(8).items()]
    return out


def _order_progress(end, cfg, alerts, caps) -> list[dict]:
    if not (is_mapped("demand_orders") and is_mapped("production_actuals")):
        return []
    orders = load_entity("demand_orders")
    act = load_entity("production_actuals", date_to=end)
    if orders.empty or act.empty or "order_id" not in act:
        return []
    caps["order_progress"] = True
    plan_cfg = get_settings("planning")
    if "status" in orders:
        open_set = {norm_key(s) for s in plan_cfg["open_statuses"]}
        orders = orders[orders["status"].map(norm_key).isin(open_set)]
    qty_col = "good_qty" if "good_qty" in act else "actual_qty"
    produced = act.groupby("order_id")[qty_col].sum()
    last_prod = act.groupby("order_id")["date"].max()
    o = orders[orders["order_id"].isin(produced.index) | (orders["due_date"] <= pd.Timestamp(end))].copy()
    o["produced_qty"] = o["order_id"].map(produced).fillna(0)
    o["complete_pct"] = (100 * o["produced_qty"] / o["quantity"]).clip(upper=999).round(1)
    o["last_production"] = o["order_id"].map(last_prod)
    endts = pd.Timestamp(end)
    start_col = o["release_date"] if "release_date" in o else o["due_date"] - pd.Timedelta(days=7)
    window = (o["due_date"] - start_col).dt.total_seconds().replace(0, np.nan)
    elapsed = ((endts - start_col).dt.total_seconds() / window).clip(0, 1).fillna(1)
    o["expected_pct"] = (100 * elapsed).round(1)

    def status(r):
        if r.complete_pct >= 100:
            return "COMPLETE"
        if pd.notna(r.due_date) and r.due_date < endts:
            return "OVERDUE"
        if r.expected_pct - r.complete_pct > cfg["order_behind_pct"]:
            return "BEHIND"
        return "ON_TRACK"
    o["progress_status"] = o.apply(status, axis=1)
    rank = {"OVERDUE": 0, "BEHIND": 1, "ON_TRACK": 2, "COMPLETE": 3}
    o = o.sort_values(["progress_status", "due_date"], key=lambda s: s.map(rank) if s.name == "progress_status" else s)
    for _, r in o[o.progress_status == "OVERDUE"].head(10).iterrows():
        alerts.append(_alert("high", "ORDER_OVERDUE", r.order_id, end,
                             f"Order {r.order_id} overdue: {r.complete_pct}% complete (due {r.due_date.date()})",
                             r.complete_pct, 100))
    for _, r in o[o.progress_status == "BEHIND"].head(10).iterrows():
        alerts.append(_alert("medium", "ORDER_BEHIND", r.order_id, end,
                             f"Order {r.order_id} behind: {r.complete_pct}% done vs {r.expected_pct}% expected",
                             r.complete_pct, r.expected_pct))
    cols = [c for c in ("order_id", "product_id", "plant_id", "quantity", "produced_qty", "complete_pct", "expected_pct",
                        "due_date", "priority", "progress_status", "last_production") if c in o]
    return records(o[cols], 300)


def acknowledge(alert_id: str, by: str | None = None, note: str | None = None) -> None:
    with SessionLocal() as s:
        s.merge(AlertAck(alert_id=alert_id, acked_by=by, note=note))
        s.commit()
