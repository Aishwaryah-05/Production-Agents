from langchain_core.tools import tool

from ..engines.oee import oee_summary
from .base import Agent
from .common_tools import COMMON_TOOLS, compact

PERSONA = """You are the OEE PERFORMANCE AGENT. You compute and explain Overall Equipment Effectiveness
(Availability x Performance x Quality), benchmark lines against world class (85%), break losses into the six big
losses, and recommend the improvement actions with the biggest gain in good units."""


def _digest(r: dict) -> dict:
    return {"range": r["range"], "overall": r.get("overall"), "by_line": r.get("by_line"), "by_shift": r.get("by_shift"),
            "six_big_losses": r.get("six_big_losses", [])[:8], "top_reasons": r.get("downtime_reasons", [])[:6],
            "worst_machines": r.get("reliability", [])[:5], "insights": r.get("insights"), "method": r.get("meta")}


@tool
def get_oee_summary(date_from: str = "", date_to: str = "", line_id: str = "") -> str:
    """OEE, availability, performance, quality overall, by line and by shift, plus losses. Dates YYYY-MM-DD (default last 30 days)."""
    return compact(_digest(oee_summary(date_from or None, date_to or None, line_id or None)))


@tool
def get_oee_trend(date_from: str = "", date_to: str = "", line_id: str = "") -> str:
    """Daily OEE trend (optionally for one line)."""
    r = oee_summary(date_from or None, date_to or None, line_id or None)
    return compact([{k: t[k] for k in ("date", "oee_pct", "availability_pct", "performance_pct", "quality_pct")} for t in r.get("trend", [])])


@tool
def get_loss_analysis(line_id: str = "") -> str:
    """Six big losses, loss waterfall in minutes and downtime reasons, optionally for one line."""
    r = oee_summary(line_id=line_id or None)
    return compact({"waterfall": r.get("waterfall"), "six_big_losses": r.get("six_big_losses"),
                    "reasons": r.get("downtime_reasons", [])[:10], "reliability": r.get("reliability", [])[:8]})


TOOLS = [get_oee_summary, get_oee_trend, get_loss_analysis, *COMMON_TOOLS]


def offline(question: str):
    r = oee_summary()
    steps = [{"tool": "get_oee_summary", "input": {}, "output": compact(_digest(r))[:2000]}]
    o = r.get("overall")
    if not o:
        return "No production actuals found for OEE. Map 'production_actuals' in the Data Hub.", steps
    q = question.lower()
    if "loss" in q or "reason" in q or "downtime" in q:
        six = "\n".join(f"- {x['category']} ({x['group']}): {x['minutes']:,} min" for x in r["six_big_losses"])
        return f"Six big losses ({r['range']['from']} -> {r['range']['to']}):\n{six}", steps
    lines = "\n".join(f"- **{x['line_id']}**: OEE {x['oee_pct']}% (A {x['availability_pct']} / P {x['performance_pct']} / "
                      f"Q {x['quality_pct']}) - {x['class']}" for x in r["by_line"])
    ins = "\n".join(f"- {i}" for i in r["insights"])
    return (f"**OEE {o['oee_pct']}%** ({o['class']}) for {r['range']['from']} -> {r['range']['to']}: "
            f"Availability {o['availability_pct']}%, Performance {o['performance_pct']}%, Quality {o['quality_pct']}%.\n\n"
            f"By line:\n{lines}\n\nInsights:\n{ins}\n\n_(Offline mode.)_"), steps


AGENT = Agent("oee", "OEE Performance Agent", PERSONA, TOOLS, offline, [
    "What is our OEE this month and what drives it?",
    "Which line has the worst OEE and why?",
    "Show the six big losses",
    "Compare shifts A, B and C",
    "How many extra units if every line hits 75% OEE?",
])
