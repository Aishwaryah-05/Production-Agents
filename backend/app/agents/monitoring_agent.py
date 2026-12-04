from langchain_core.tools import tool

from ..engines.monitoring import monitoring_summary
from ..services import plan_store
from .base import Agent
from .common_tools import COMMON_TOOLS, compact

PERSONA = """You are the PRODUCTION MONITORING AGENT. You watch shop-floor execution against plan: output vs target,
scrap, downtime, machine health (telemetry anomalies), quality and order progress. You raise and explain alerts,
find root causes and tell supervisors exactly what to do next shift."""


def _digest(r: dict) -> dict:
    return {"range": r["range"], "kpis": r["kpis"], "deltas_vs_previous_period": r.get("deltas"),
            "by_line": r.get("by_line"), "latest_day": r.get("latest_day"),
            "downtime_pareto": r.get("downtime", {}).get("pareto", [])[:6],
            "alert_counts": r.get("alert_counts"), "top_alerts": [a["message"] for a in r.get("alerts", [])[:10]],
            "machines_not_ok": [m for m in r.get("machines", []) if m["health"] != "OK"][:6]}


@tool
def get_monitoring_summary(date_from: str = "", date_to: str = "", line_id: str = "") -> str:
    """Production vs target, yield, scrap, downtime pareto, alerts. Dates YYYY-MM-DD (default: last 7 days of data)."""
    return compact(_digest(monitoring_summary(date_from or None, date_to or None, line_id or None)))


@tool
def get_alerts(severity: str = "") -> str:
    """List current alerts (optionally only 'high', 'medium' or 'low')."""
    r = monitoring_summary()
    al = [a for a in r.get("alerts", []) if not severity or a["severity"] == severity.lower()]
    return compact(al[:30])


@tool
def get_order_progress(order_id: str = "") -> str:
    """Progress of open orders: produced vs ordered, expected %, ON_TRACK/BEHIND/OVERDUE. Optional order_id."""
    r = monitoring_summary()
    rows = r.get("orders", [])
    if order_id:
        rows = [o for o in rows if str(o["order_id"]).lower() == order_id.lower()]
    return compact(rows[:30]) if rows else "No order progress available (map demand_orders and production_actuals with order_id)."


@tool
def get_machine_health(machine_id: str = "") -> str:
    """Telemetry-based machine health (anomalies, state, sensor averages). Optional machine_id."""
    r = monitoring_summary()
    rows = r.get("machines", [])
    if machine_id:
        rows = [m for m in rows if m["machine_id"].lower() == machine_id.lower()]
    return compact(rows[:20]) if rows else "No telemetry mapped."


@tool
def compare_plan_vs_actual() -> str:
    """Compare the latest published plan quantity per line/date with actual production."""
    run = plan_store.get_plan()
    if not run:
        return "No plan available."
    import pandas as pd
    sch = pd.DataFrame(run.result["schedule"])
    if sch.empty:
        return "Plan has no schedule."
    planned = sch.groupby(["date", "line_id"])["qty"].sum().reset_index()
    r = monitoring_summary(planned["date"].min(), planned["date"].max())
    act = pd.DataFrame(r.get("trend_by_line", []))
    if act.empty:
        return compact({"note": "No actuals yet for the plan horizon", "planned": planned.head(20).to_dict("records")})
    act["date"] = act["date"].str[:10]
    m = planned.merge(act[["date", "line_id", "actual_qty"]], on=["date", "line_id"], how="left")
    m["adherence_pct"] = (100 * m["actual_qty"] / m["qty"]).round(1)
    return compact(m.tail(30).to_dict("records"))


TOOLS = [get_monitoring_summary, get_alerts, get_order_progress, get_machine_health, compare_plan_vs_actual, *COMMON_TOOLS]


def offline(question: str):
    q = question.lower()
    r = monitoring_summary()
    steps = [{"tool": "get_monitoring_summary", "input": {}, "output": compact(_digest(r))[:2000]}]
    if not r.get("kpis"):
        return "No production actuals found. Map 'production_actuals' in the Data Hub.", steps
    k = r["kpis"]
    if "alert" in q:
        al = r["alerts"][:10]
        return "Top alerts:\n" + "\n".join(f"- [{a['severity'].upper()}] {a['message']}" for a in al), steps
    if any(w in q for w in ("machine", "telemetry", "sensor", "anomal")):
        ms = [m for m in r["machines"] if m["health"] != "OK"][:8]
        return "Machines needing attention:\n" + ("\n".join(f"- **{m['machine_id']}** ({m['health']}): {m['anomalies_24h']} anomalies/24h, "
                                                            f"state {m['last_state']}" for m in ms) or "- none"), steps
    if any(w in q for w in ("order", "behind", "overdue", "progress")):
        os_ = [o for o in r["orders"] if o["progress_status"] in ("OVERDUE", "BEHIND")][:10]
        return "Orders at risk:\n" + ("\n".join(f"- {o['order_id']}: {o['complete_pct']}% done, expected {o['expected_pct']}% "
                                                f"({o['progress_status']})" for o in os_) or "- none"), steps
    if "downtime" in q or "stop" in q:
        p = r["downtime"]["pareto"][:6]
        return "Downtime pareto:\n" + "\n".join(f"- {x['reason']}: {x['minutes']:,.0f} min ({x['events']} events)" for x in p), steps
    worst = min(r["by_line"], key=lambda x: x.get("attainment_pct") or 999) if r["by_line"] else None
    return (f"**{r['range']['from']} -> {r['range']['to']}**: output {k['actual_qty']:,.0f} vs target {k.get('target_qty') or 0:,.0f} "
            f"(attainment {k.get('attainment_pct')}%), yield {k.get('yield_pct')}%, scrap {k.get('scrap_pct')}%, "
            f"downtime {k.get('downtime_min') or 0:,.0f} min. "
            + (f"Weakest line: **{worst['line_id']}** at {worst.get('attainment_pct')}%. " if worst else "")
            + f"Open alerts: {r['alert_counts']}.\n\n_(Offline mode.)_"), steps


AGENT = Agent("monitoring", "Production Monitoring Agent", PERSONA, TOOLS, offline, [
    "How did production go in the last 7 days?",
    "Show me the high severity alerts",
    "Which machines are unhealthy?",
    "Which orders are behind schedule?",
    "What is the top downtime reason?",
])
