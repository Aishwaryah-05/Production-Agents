import re

import pandas as pd
from langchain_core.tools import tool

from ..data.repository import load_entity
from ..engines.common import norm_key
from ..engines.oee import oee_summary
from ..engines.planning import run_plan
from ..services import pipeline_service, plan_store
from ..services.settings_service import get_settings
from .base import Agent
from .common_tools import COMMON_TOOLS, compact

PERSONA = """You are the PRODUCTION PLANNING AGENT for a manufacturing plant.
You turn demand (production orders / POs from supply chain) into a finite-capacity schedule by line and shift,
check material availability (BOM vs inventory + incoming POs) and labour needs, and recommend actions
(overtime, re-sequencing, expediting materials, moving orders between lines). You can use real OEE to set a realistic
planning efficiency."""


def _plan_digest(res: dict) -> dict:
    late = sorted([o for o in res["orders"] if o["late_days"]], key=lambda o: -o["late_days"])[:8]
    return {"kpis": res["kpis"], "recommendations": res["recommendations"], "line_utilization": res["line_utilization"],
            "late_orders": [{k: o[k] for k in ("order_id", "product_id", "quantity", "due_date", "planned_finish", "late_days")} for o in late],
            "material_shortages": res["material_shortages"][:10], "labour": res["labour"]["summary"], "warnings": res["warnings"][:5]}


@tool
def run_production_plan(start_date: str = "", horizon_days: int = 0, plant_id: str = "", efficiency_pct: float = 0) -> str:
    """Create a new finite-capacity production plan for all open orders. Optional: start_date (YYYY-MM-DD),
    horizon_days, plant_id, efficiency_pct. Saves the plan and returns KPIs, late orders, shortages, recommendations."""
    params = {k: v for k, v in {"start_date": start_date or None, "horizon_days": horizon_days or None,
                                "plant_id": plant_id or None, "efficiency_pct": efficiency_pct or None}.items() if v}
    res = run_plan(params)
    run = plan_store.save_plan(params, res)
    return compact({"plan_id": run.id, **_plan_digest(res)})


@tool
def get_latest_plan() -> str:
    """Return the KPIs and recommendations of the latest (or published) plan without re-planning."""
    run = plan_store.get_plan()
    if not run:
        return "No plan yet. Call run_production_plan."
    return compact({"plan_id": run.id, "status": run.status, "created_at": str(run.created_at), **_plan_digest(run.result)})


@tool
def get_order_schedule(order_id: str) -> str:
    """Return the planned stages, lines, start/finish and material status of one order from the latest plan."""
    run = plan_store.get_plan()
    if not run:
        return "No plan yet."
    o = next((o for o in run.result["orders"] if o["order_id"].lower() == order_id.lower()), None)
    if not o:
        return f"Order {order_id} is not in the latest plan."
    rows = [s for s in run.result["schedule"] if s["order_id"] == o["order_id"]]
    short = [s for s in run.result["material_shortages"] if s["order_id"] == o["order_id"]]
    return compact({"order": o, "allocations": rows[:30], "shortages": short})


@tool
def list_open_orders(limit: int = 25) -> str:
    """List open demand orders (any mapped source + orders pushed by other teams), soonest due first."""
    df = load_entity("demand_orders")
    if df.empty:
        return "No demand orders mapped."
    if "status" in df:
        open_set = {norm_key(s) for s in get_settings("planning")["open_statuses"]}
        df = df[df["status"].map(norm_key).isin(open_set)]
    df = df.sort_values("due_date").head(limit)
    df["due_date"] = df["due_date"].dt.date.astype(str)
    return compact(df.drop(columns=[c for c in df.columns if "date" in c and c != "due_date"]).to_dict("records"))


@tool
def get_realistic_efficiency() -> str:
    """Use the OEE agent's last 30 days of OEE per line to suggest a realistic planning efficiency."""
    o = oee_summary()
    if not o.get("overall"):
        return "No OEE available."
    return compact({"overall_oee_pct": o["overall"]["oee_pct"], "by_line": [{"line_id": r["line_id"], "oee_pct": r["oee_pct"]} for r in o["by_line"]],
                    "current_planning_efficiency_pct": get_settings("planning")["efficiency_pct"]})


@tool
def run_planning_pipeline(start_date: str = "", horizon_days: int = 0, plant_id: str = "", efficiency_source: str = "") -> str:
    """Run the 9-step planning pipeline (inputs, demand, rough_cut, materials, schedule, labour, exceptions) and stop at human approval."""
    params = {k: v for k, v in {"start_date": start_date or None, "horizon_days": horizon_days or None,
                                "plant_id": plant_id or None, "efficiency_source": efficiency_source or None}.items() if v}
    try:
        r = pipeline_service.start_pipeline(params, trigger="manual", sync=True)
    except pipeline_service.PipelineConflictError as e:
        return str(e)
    return compact({
        "run_id": r["id"], "status": r["status"], "plan_id": r.get("plan_id"),
        "steps": [{"key": s["key"], "status": s["status"], "summary": s["summary"], "metrics": s["metrics"]} for s in r["steps"]],
    })


@tool
def get_pipeline_status(run_id: str = "") -> str:
    """Get the status and step summaries of the latest (or specified) planning pipeline run."""
    r = pipeline_service.get_pipeline_run(run_id or None)
    if not r:
        return "No pipeline run yet."
    return compact({
        "run_id": r["id"], "status": r["status"], "trigger": r["trigger"], "plan_id": r.get("plan_id"),
        "steps": [{"key": s["key"], "status": s["status"], "summary": s["summary"], "duration_ms": s["duration_ms"]} for s in r["steps"]],
    })


@tool
def explain_step(step_key: str, run_id: str = "") -> str:
    """Return compact metrics, warnings and top detail rows for one pipeline step (inputs, demand, rough_cut, materials, schedule, labour, exceptions, approval, feedback)."""
    r = pipeline_service.get_pipeline_run(run_id or None)
    if not r:
        return "No pipeline run yet."
    s = next((x for x in r.get("steps", []) if x["key"].lower() == step_key.lower()), None)
    if not s:
        return f"Unknown step '{step_key}'."
    return compact({
        "run_id": r["id"], "key": s["key"], "title": s["title"], "status": s["status"],
        "summary": s["summary"], "metrics": s["metrics"], "warnings": s["warnings"], "details": (s.get("details") or [])[:15],
    })


TOOLS = [run_production_plan, run_planning_pipeline, get_pipeline_status, explain_step,
         get_latest_plan, get_order_schedule, list_open_orders, get_realistic_efficiency, *COMMON_TOOLS]


def offline(question: str):
    q = question.lower()
    steps = []
    if any(w in q for w in ("which step failed", "step failed", "pipeline status", "pipeline")):
        if "run" in q or "start" in q:
            out = run_planning_pipeline.invoke({})
            steps.append({"tool": "run_planning_pipeline", "input": {}, "output": out[:2000]})
            r = pipeline_service.get_pipeline_run()
            lines = "\n".join(f"- **{s['title']}** (`{s['status']}`): {s['summary']}" for s in (r or {}).get("steps", []))
            return f"Pipeline run `{(r or {}).get('id', '')[:8]}` status **{(r or {}).get('status')}**:\n{lines}", steps
        out = get_pipeline_status.invoke({})
        steps.append({"tool": "get_pipeline_status", "input": {}, "output": out[:2000]})
        r = pipeline_service.get_pipeline_run()
        if not r:
            return "No pipeline run yet. Click **Run planning agent** or ask me to run the pipeline.", steps
        failed = [s for s in r["steps"] if s["status"] == "FAILED"]
        if failed:
            f = failed[0]
            return f"Step **{f['title']}** (`{f['key']}`) failed: {f['summary']}", steps
        lines = "\n".join(f"- **{s['title']}** (`{s['status']}`): {s['summary']}" for s in r["steps"])
        return f"Pipeline run `{r['id'][:8]}` ({r['status']}):\n{lines}", steps
    run = plan_store.get_plan()
    known = {o["order_id"].lower(): o for o in (run.result["orders"] if run else [])}
    token = next((t for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9_\-/.]*\d[A-Za-z0-9]*", question) if t.lower() in known), None)
    if token:
        out = get_order_schedule.invoke({"order_id": token})
        steps.append({"tool": "get_order_schedule", "input": {"order_id": token}, "output": out[:2000]})
        o = known.get(token.lower())
        if o:
            st = "; ".join(f"{s['stage']} on {s['line_id']} {s['start'][:16]} -> {s['end'][:16]}" for s in o["stages"])
            return (f"**{o['order_id']}** ({o['product_id']}, {o['quantity']:,.0f} units) is **{o['status']}**, "
                    f"planned {o['planned_start'] or '-'} -> {o['planned_finish'] or '-'}, due {o['due_date']}. "
                    f"{'Late by ' + str(o['late_days']) + ' days. ' if o['late_days'] else 'On time. '}"
                    f"Material: {o['material_status']}.\n\nStages: {st}"), steps
        return out, steps
    rerun = any(w in q for w in ("run", "create", "new plan", "replan", "re-plan", "generate", "make a plan"))
    run = plan_store.get_plan()
    if rerun or not run:
        res = run_plan({})
        run = plan_store.save_plan({}, res)
        steps.append({"tool": "run_production_plan", "input": {}, "output": compact(res["kpis"])})
    res = run.result
    k = res["kpis"]
    if any(w in q for w in ("material", "short", "inventory", "stock")):
        sh = res["material_summary"][:8]
        body = "\n".join(f"- {m['material_id']}: need {m['required_qty']:,.0f}, have {m['available_at_start']:,.0f}, "
                         f"incoming {m['incoming_qty']:,.0f} -> **{m['status']}** (short {m['short_qty']:,.0f})" for m in sh)
        return f"Material check for plan {run.id[:8]} ({k['material_short_orders']} orders at risk):\n{body}", steps
    if any(w in q for w in ("labour", "labor", "workforce", "people", "headcount")):
        s = res["labour"]["summary"]
        return (f"Labour need: {s['labour_hours']:,.0f} labour-hours, peak {s['peak_headcount']:.0f} people per shift, "
                f"{s['shifts_short_of_people']} shifts short of people."), steps
    recs = "\n".join(f"- **{r['title']}** - {r['detail']}" for r in res["recommendations"])
    return (f"**Plan {run.id[:8]}** ({k.get('horizon_start')} -> {k.get('horizon_end')}): "
            f"{k.get('orders_scheduled')}/{k.get('orders_total')} orders scheduled, on-time {k.get('on_time_pct')}%, "
            f"{k.get('orders_late')} late. Bottleneck {k.get('bottleneck_line')} at {k.get('bottleneck_utilization_pct')}%.\n\n"
            f"Recommendations:\n{recs}\n\n_(Offline mode: connect Domo AI in backend/.env for free-form answers.)_"), steps


AGENT = Agent("planning", "Production Planning Agent", PERSONA, TOOLS, offline, [
    "Create a new plan for all open orders",
    "Which orders will be late and why?",
    "Do we have material shortages?",
    "What is the schedule for PO-000001?",
    "Suggest a realistic efficiency based on OEE",
])
