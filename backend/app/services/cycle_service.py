"""
Closed-loop agent cycle: the full production loop run as one visible, auditable sequence.

    1 inputs   - what other teams' agents and systems have delivered (readiness)
    2 plan     - planning engine: how and when every order will be delivered
    3 monitor  - monitoring engine: execution vs target, alerts, machine floor
    4 oee      - OEE engine: availability, speed, quality and the biggest losses
    5 replan   - planning engine again, with line efficiency taken from measured OEE
    6 briefing - the agent explains the loop (LLM when configured, deterministic otherwise)

Engines calculate every number. The re-plan is saved as a DRAFT plan for a planner to approve;
this service never publishes a plan or writes another team's tables.
"""
from __future__ import annotations

import copy
import datetime as dt
import logging
import math
import threading
import time
import uuid
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import defer

from ..agents.registry import get_agent
from ..core.database import CycleRun, SessionLocal, utcnow
from ..engines.monitoring import machine_floor, monitoring_summary
from ..engines.oee import oee_summary
from ..engines.planning import check_inputs_readiness, run_plan
from . import plan_store

log = logging.getLogger("app.cycle")

STEPS: tuple[tuple[str, str, str], ...] = (
    ("inputs", "Inputs from other teams", "planning"),
    ("plan", "Plan production and deliveries", "planning"),
    ("monitor", "Monitor execution and machines", "monitoring"),
    ("oee", "Measure OEE and losses", "oee"),
    ("replan", "Re-plan with measured performance", "planning"),
    ("briefing", "Agent briefing", "planning"),
)
_lock = threading.Lock()


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _initial_steps() -> list[dict]:
    return [{"key": k, "title": t, "agent": a, "status": "WAITING", "started_at": None, "finished_at": None,
             "duration_ms": None, "summary": "", "metrics": {}, "data": {}, "warnings": []} for k, t, a in STEPS]


def serialize(run: CycleRun, include_data: bool = True) -> dict:
    steps = run.steps or []
    if not include_data:
        steps = [{k: v for k, v in s.items() if k != "data"} for s in steps]
    return {"id": run.id, "created_at": run.created_at.isoformat() if run.created_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "status": run.status, "trigger": run.trigger, "steps": steps, "replan_plan_id": run.replan_plan_id}


def _clean(v):
    """JSON-safe copy: numpy scalars -> python, NaN/inf -> None, dates -> ISO strings."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        try:
            v = v.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def _save(run_id: str, steps: list[dict], **fields) -> None:
    with SessionLocal() as s:
        run = s.get(CycleRun, run_id)
        if run:
            run.steps = _clean(copy.deepcopy(steps))
            for k, v in fields.items():
                setattr(run, k, v)
            s.commit()


# ------------------------------------------------------------------ steps
def _step_inputs(ctx: dict) -> dict:
    r = check_inputs_readiness()
    ctx["readiness"] = r
    rows = [{k: d.get(k) for k in ("entity", "label", "provider_hint", "required", "mapped", "row_count",
                                   "latest_date", "status")} for d in r.get("details", [])]
    m = r.get("metrics", {})
    summary = (f"{m.get('total', len(rows))} input data feeds from other teams: {m.get('ready', 0)} fresh, "
               f"{m.get('stale', 0)} stale, {m.get('missing', 0)} required missing, "
               f"{m.get('optional_missing', 0)} optional missing")
    return {"status": "DONE" if r.get("can_run") else "FAILED", "summary": summary,
            "metrics": r.get("metrics", {}), "data": {"inputs": rows}, "warnings": r.get("warnings", []),
            "stop": not r.get("can_run")}


def _plan_view(res: dict) -> dict:
    orders = sorted(res.get("orders", []), key=lambda o: (o.get("due_date") or "9999"))
    keep = ("order_id", "product_id", "quantity", "priority", "due_date", "planned_start", "planned_finish",
            "status", "late_days", "late_reason", "material_status")
    return {
        "kpis": res.get("kpis", {}),
        "deliveries": [{k: o.get(k) for k in keep} for o in orders],
        "line_utilization": res.get("line_utilization", []),
        "recommendations": res.get("recommendations", [])[:8],
    }


def _step_plan(ctx: dict) -> dict:
    res = run_plan({})
    ctx["plan"] = res
    k = res.get("kpis", {})
    if not k.get("orders_total"):
        return {"status": "FAILED", "summary": (res.get("warnings") or ["No open orders to plan."])[0], "stop": True}
    return {"summary": f"{k.get('orders_scheduled')} of {k.get('orders_total')} orders scheduled, "
                       f"{k.get('on_time_pct')}% on time, {k.get('orders_late')} late",
            "metrics": {key: k.get(key) for key in ("orders_total", "orders_scheduled", "on_time_pct", "orders_late",
                                                    "orders_waiting_material", "avg_utilization_pct", "bottleneck_line",
                                                    "efficiency_pct", "horizon_start", "horizon_end")},
            "data": _plan_view(res), "warnings": res.get("warnings", [])[:8]}


def _step_monitor(ctx: dict) -> dict:
    m = monitoring_summary()
    f = machine_floor()
    ctx["monitor"], ctx["floor"] = m, f
    k = m.get("kpis", {})
    open_alerts = [a for a in m.get("alerts", []) if not a.get("acknowledged")]
    sev = {s: sum(1 for a in open_alerts if a["severity"] == s) for s in ("high", "medium", "low")}
    c = f.get("counts", {})
    return {"summary": f"Attainment {k.get('attainment_pct')}% over {m.get('range', {}).get('from')} to "
                       f"{m.get('range', {}).get('to')}; {sev['high']} high alerts; machines "
                       f"{c.get('OK', 0)} OK, {c.get('WARNING', 0)} warning, {c.get('CRITICAL', 0)} critical",
            "metrics": {"attainment_pct": k.get("attainment_pct"), "actual_qty": k.get("actual_qty"),
                        "yield_pct": k.get("yield_pct"), "scrap_pct": k.get("scrap_pct"),
                        "downtime_min": k.get("downtime_min"), "alerts_high": sev["high"],
                        "alerts_medium": sev["medium"], "machines_ok": c.get("OK", 0),
                        "machines_warning": c.get("WARNING", 0), "machines_critical": c.get("CRITICAL", 0)},
            "data": {"range": m.get("range"), "by_line": m.get("by_line", []), "trend": m.get("trend", []),
                     "alerts": open_alerts[:15], "machines": f.get("machines", []), "lines": f.get("lines", []),
                     "downtime": (m.get("downtime") or {}).get("pareto", [])[:8]},
            "warnings": m.get("warnings", [])}


def _step_oee(ctx: dict) -> dict:
    o = oee_summary()
    ctx["oee"] = o
    ov = o.get("overall", {})
    if not ov:
        return {"status": "FAILED", "summary": (o.get("warnings") or ["No OEE data."])[0]}
    return {"summary": f"OEE {ov.get('oee_pct')}% (availability {ov.get('availability_pct')}%, performance "
                       f"{ov.get('performance_pct')}%, quality {ov.get('quality_pct')}%)",
            "metrics": {k: ov.get(k) for k in ("oee_pct", "availability_pct", "performance_pct", "quality_pct",
                                               "downtime_min", "reject_qty", "class")},
            "data": {"range": o.get("range"), "by_line": o.get("by_line", []), "trend": o.get("trend", []),
                     "six_big_losses": o.get("six_big_losses", []), "reliability": o.get("reliability", [])[:10],
                     "insights": o.get("insights", [])},
            "warnings": o.get("warnings", [])}


def _step_replan(ctx: dict) -> dict:
    params = {"efficiency_source": "oee"}
    res = run_plan(params)
    before, after = ctx["plan"].get("kpis", {}), res.get("kpis", {})
    plan = plan_store.save_plan({**params, "source": "closed_loop_cycle"}, res)
    ctx["replan"], ctx["replan_id"] = res, plan.id
    keys = ("orders_total", "orders_scheduled", "on_time_pct", "orders_late", "orders_waiting_material",
            "avg_utilization_pct", "bottleneck_line", "efficiency_pct")
    compare = [{"kpi": k, "initial_plan": before.get(k), "replan": after.get(k)} for k in keys]
    delta = None
    if before.get("on_time_pct") is not None and after.get("on_time_pct") is not None:
        delta = round(after["on_time_pct"] - before["on_time_pct"], 1)
    # Orders whose delivery changes once real performance is used
    b_orders = {o["order_id"]: o for o in ctx["plan"].get("orders", [])}
    changed = []
    for o in res.get("orders", []):
        p = b_orders.get(o["order_id"])
        day_a, day_b = (p or {}).get("planned_finish"), o.get("planned_finish")
        moved = (day_a or "")[:10] != (day_b or "")[:10]   # a delivery moves when its finish date changes
        if p and (moved or p.get("status") != o.get("status")):
            changed.append({"order_id": o["order_id"], "product_id": o.get("product_id"), "due_date": o.get("due_date"),
                            "initial_finish": p.get("planned_finish"), "replan_finish": o.get("planned_finish"),
                            "initial_status": p.get("status"), "replan_status": o.get("status"),
                            "late_days": o.get("late_days")})
    changed.sort(key=lambda r: -(r.get("late_days") or 0))
    return {"summary": f"With efficiency from measured OEE, on-time becomes {after.get('on_time_pct')}%"
                       + (f" ({'+' if delta >= 0 else ''}{delta} pts vs initial plan)" if delta is not None else "")
                       + f"; {len(changed)} deliveries move. Saved as a draft plan for planner approval.",
            "metrics": {"on_time_pct_initial": before.get("on_time_pct"), "on_time_pct_replan": after.get("on_time_pct"),
                        "on_time_delta_pts": delta, "orders_late_initial": before.get("orders_late"),
                        "orders_late_replan": after.get("orders_late"), "deliveries_changed": len(changed),
                        "draft_plan_id": plan.id},
            "data": {"compare": compare, "changed": changed[:100], "line_efficiency_pct": after.get("line_efficiency_pct"),
                     "recommendations": res.get("recommendations", [])[:8]},
            "warnings": res.get("warnings", [])[:8]}


def _step_briefing(ctx: dict, steps: list[dict]) -> dict:
    facts = {s["key"]: {"summary": s["summary"], "metrics": s["metrics"]} for s in steps if s["key"] != "briefing"}
    fallback = [f"{s['title']}: {s['summary']}" for s in steps if s["key"] != "briefing" and s["summary"]]
    recs = (ctx.get("replan") or ctx.get("plan") or {}).get("recommendations", [])[:3]
    fallback += [f"Action: {r.get('title')}" for r in recs if r.get("title")]
    text, mode = get_agent("planning").narrate(
        "the closed production loop: inputs, plan, execution, OEE and the re-plan", facts, fallback)
    return {"summary": "Briefing written by the agent" if mode != "offline" else "Briefing from engine results (offline mode)",
            "metrics": {"mode": mode}, "data": {"text": text}}


EXEC: dict[str, Callable] = {"inputs": _step_inputs, "plan": _step_plan, "monitor": _step_monitor,
                             "oee": _step_oee, "replan": _step_replan}


def _execute(run_id: str) -> None:
    ctx: dict = {}
    steps = _initial_steps()
    status = "DONE"
    for i, s in enumerate(steps):
        s["status"], s["started_at"] = "RUNNING", _now()
        _save(run_id, steps)
        t0 = time.perf_counter()
        try:
            out = _step_briefing(ctx, steps) if s["key"] == "briefing" else EXEC[s["key"]](ctx)
            s.update(status=out.get("status", "DONE"), summary=out.get("summary", ""), metrics=out.get("metrics", {}),
                     data=out.get("data", {}), warnings=out.get("warnings", []))
            stop = out.get("stop") or (s["status"] == "FAILED" and s["key"] in ("inputs", "plan"))
        except Exception as e:  # noqa: BLE001 - recorded on the step, shown to the user
            log.exception("Cycle step %s failed", s["key"])
            s.update(status="FAILED", summary=f"{type(e).__name__}: {str(e)[:300]}")
            stop = s["key"] in ("inputs", "plan")
        s["finished_at"] = _now()
        s["duration_ms"] = round((time.perf_counter() - t0) * 1000)
        if s["status"] == "FAILED":
            status = "PARTIAL"
        if stop:
            for rest in steps[i + 1:]:
                rest.update(status="SKIPPED", summary=f"Skipped because '{s['title']}' did not complete.")
            status = "FAILED"
            break
        _save(run_id, steps, replan_plan_id=ctx.get("replan_id"))
    _save(run_id, steps, status=status, finished_at=utcnow(), replan_plan_id=ctx.get("replan_id"))


def start_cycle(trigger: str = "manual", sync: bool = False) -> dict:
    with _lock:
        with SessionLocal() as s:
            running = s.scalars(select(CycleRun).where(CycleRun.status == "RUNNING")).first()
            if running and (utcnow() - running.created_at).total_seconds() < 900:
                raise RuntimeError("A closed-loop run is already in progress.")
            run = CycleRun(id=str(uuid.uuid4()), created_at=utcnow(), status="RUNNING", trigger=trigger,
                           steps=_initial_steps())
            s.add(run)
            s.commit()
            out = serialize(run)
    if sync:
        _execute(out["id"])
        return get_cycle(out["id"]) or out
    threading.Thread(target=_execute, args=(out["id"],), daemon=True, name=f"cycle-{out['id'][:8]}").start()
    return out


def list_cycles(limit: int = 20) -> list[dict]:
    """Run headers only; step data is large and is loaded per run by get_cycle."""
    with SessionLocal() as s:
        rows = s.scalars(select(CycleRun).options(defer(CycleRun.steps)).order_by(CycleRun.created_at.desc()).limit(limit)).all()
        return [{"id": r.id, "created_at": r.created_at.isoformat() if r.created_at else None,
                 "finished_at": r.finished_at.isoformat() if r.finished_at else None, "status": r.status,
                 "trigger": r.trigger, "replan_plan_id": r.replan_plan_id} for r in rows]


def get_cycle(run_id: str | None = None) -> dict | None:
    with SessionLocal() as s:
        run = (s.scalars(select(CycleRun).order_by(CycleRun.created_at.desc())).first()
               if not run_id or run_id == "latest" else s.get(CycleRun, run_id))
        return serialize(run) if run else None
