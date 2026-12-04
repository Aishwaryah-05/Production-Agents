"""Downloadable reports for a closed-loop run: Excel workbook and a print-ready HTML page (save as PDF)."""
from __future__ import annotations

import html
import io

import pandas as pd

from ..core.config import settings


def _step(run: dict, key: str) -> dict:
    return next((s for s in run.get("steps", []) if s["key"] == key), {})


def _label(k: str) -> str:
    return str(k).replace("_pct", " %").replace("_", " ").strip().capitalize()


# ------------------------------------------------------------------ Excel
def excel_report(run: dict) -> bytes:
    sheets: dict[str, pd.DataFrame] = {
        "Summary": pd.DataFrame([{"step": s["title"], "status": s["status"], "summary": s["summary"],
                                  "duration_ms": s.get("duration_ms")} for s in run["steps"]]),
    }
    for key in ("inputs", "plan", "monitor", "oee", "replan"):
        m = _step(run, key).get("metrics") or {}
        if m:
            sheets[f"{key.capitalize()} KPIs"] = pd.DataFrame([{"kpi": _label(k), "value": v} for k, v in m.items()])
    d = {k: _step(run, k).get("data") or {} for k in ("inputs", "plan", "monitor", "oee", "replan")}
    tables = {
        "Inputs": d["inputs"].get("inputs"),
        "Delivery plan": d["plan"].get("deliveries"),
        "Line utilisation": d["plan"].get("line_utilization"),
        "Alerts": d["monitor"].get("alerts"),
        "Machines": d["monitor"].get("machines"),
        "Line speed": d["monitor"].get("lines"),
        "Output by line": d["monitor"].get("by_line"),
        "OEE by line": d["oee"].get("by_line"),
        "Six big losses": d["oee"].get("six_big_losses"),
        "Machine reliability": d["oee"].get("reliability"),
        "Re-plan compare": d["replan"].get("compare"),
        "Deliveries changed": d["replan"].get("changed"),
    }
    for name, rows in tables.items():
        if rows:
            sheets[name] = pd.DataFrame(rows)
    brief = (_step(run, "briefing").get("data") or {}).get("text")
    if brief:
        sheets["Agent briefing"] = pd.DataFrame({"briefing": brief.splitlines()})

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
            ws.freeze_panes = "A2"
    return buf.getvalue()


# ------------------------------------------------------------------ HTML (print to PDF)
CSS = """
body{font-family:Montserrat,Segoe UI,Arial,sans-serif;color:#1f2f59;margin:28px;font-size:12px}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:22px 0 6px;color:#6f3dba;border-bottom:2px solid #f3eeff;padding-bottom:4px}
.meta{color:#54627e;margin:4px 0 14px}.status{display:inline-block;padding:1px 8px;border-radius:9px;background:#f3eeff;color:#6f3dba;font-weight:600}
.kpis{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}.kpi{border:1px solid #e2e4f0;border-radius:8px;padding:6px 10px;min-width:110px}
.kpi b{display:block;font-size:15px}.kpi span{color:#54627e;font-size:10.5px}
table{border-collapse:collapse;width:100%;margin:6px 0 4px;font-size:10.5px}th{background:#f3f6fb;text-align:left;padding:4px 6px}
td{padding:4px 6px;border-bottom:1px solid #eef1f6}.sum{margin:4px 0;color:#1f2f59}.brief{white-space:pre-wrap;background:#f8fafd;padding:10px;border-radius:8px}
.more{color:#98a2b3;font-size:10px}@media print{body{margin:10mm}.noprint{display:none}h2{page-break-after:avoid}table{page-break-inside:auto}}
.noprint button{font:inherit;background:#6f3dba;color:#fff;border:0;border-radius:8px;padding:8px 14px;cursor:pointer}
"""


def _fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:,.1f}" if abs(v) < 1e6 else f"{v:,.0f}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    return html.escape(str(v))


def _table(rows: list[dict] | None, cols: list[str] | None = None, limit: int = 25) -> str:
    if not rows:
        return '<p class="more">No data.</p>'
    cols = cols or list(rows[0].keys())
    head = "".join(f"<th>{html.escape(_label(c))}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{_fmt(r.get(c))}</td>" for c in cols) + "</tr>" for r in rows[:limit])
    more = f'<p class="more">Showing {limit} of {len(rows)} rows. The Excel report has all rows.</p>' if len(rows) > limit else ""
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{more}"


def _kpis(m: dict) -> str:
    return '<div class="kpis">' + "".join(
        f'<div class="kpi"><b>{_fmt(v)}</b><span>{html.escape(_label(k))}</span></div>'
        for k, v in (m or {}).items() if not isinstance(v, (dict, list)) and k != "draft_plan_id") + "</div>"


def html_report(run: dict, auto_print: bool = False) -> str:
    s = {k: _step(run, k) for k in ("inputs", "plan", "monitor", "oee", "replan", "briefing")}
    d = {k: v.get("data") or {} for k, v in s.items()}
    parts = [
        f"<h1>Production cycle report</h1><div class='meta'>{html.escape(settings.app_name)} · run "
        f"{html.escape(run['id'][:8])} · started {html.escape(str(run.get('created_at'))[:16].replace('T', ' '))} UTC · "
        f"<span class='status'>{html.escape(run['status'].replace('_', ' ').lower())}</span></div>",
        "<div class='noprint'><button onclick='window.print()'>Save as PDF</button></div>",
    ]
    if d["briefing"].get("text"):
        parts.append(f"<h2>Agent briefing</h2><div class='brief'>{html.escape(d['briefing']['text'])}</div>")
    sections = [
        ("inputs", "1. Inputs from other teams", [(None, d["inputs"].get("inputs"), None)]),
        ("plan", "2. Production and delivery plan", [
            ("Deliveries", d["plan"].get("deliveries"), ["order_id", "product_id", "quantity", "due_date", "planned_finish", "status", "late_days", "late_reason"]),
            ("Line utilisation", d["plan"].get("line_utilization"), None),
            ("Recommendations", d["plan"].get("recommendations"), ["severity", "title", "detail"])]),
        ("monitor", "3. Execution and machines", [
            ("Line speed, latest day", d["monitor"].get("lines"), ["line_id", "date", "actual_qty", "actual_rate_per_h", "ideal_rate_per_h", "speed_pct", "availability_pct", "oee_pct", "downtime_min"]),
            ("Machines", d["monitor"].get("machines"), ["machine_id", "machine_name", "line_id", "health", "last_state", "running_pct", "down_pct", "stops_24h", "downtime_24h_min", "downtime_7d_min", "last_stop_reason"]),
            ("Open alerts", d["monitor"].get("alerts"), ["severity", "type", "message", "date"])]),
        ("oee", "4. OEE and losses", [
            ("OEE by line", d["oee"].get("by_line"), ["line_id", "oee_pct", "availability_pct", "performance_pct", "quality_pct", "downtime_min", "class"]),
            ("Six big losses", d["oee"].get("six_big_losses"), None),
            ("Machine reliability", d["oee"].get("reliability"), None)]),
        ("replan", "5. Re-plan with measured performance", [
            ("Initial plan vs re-plan", d["replan"].get("compare"), None),
            ("Deliveries that change", d["replan"].get("changed"), None)]),
    ]
    for key, title, tables in sections:
        st = s[key]
        if not st:
            continue
        parts.append(f"<h2>{title}</h2><p class='sum'>{html.escape(st.get('summary') or '')}</p>{_kpis(st.get('metrics'))}")
        for sub, rows, cols in tables:
            if sub:
                parts.append(f"<h3 style='font-size:12.5px;margin:10px 0 2px'>{sub}</h3>")
            parts.append(_table(rows, cols))
    ins = d["oee"].get("insights")
    if ins:
        parts.append("<h2>OEE insights</h2><ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in ins) + "</ul>")
    script = "<script>window.addEventListener('load',()=>setTimeout(()=>window.print(),300))</script>" if auto_print else ""
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Production cycle report {run['id'][:8]}</title>"
            f"<style>{CSS}</style></head><body>{''.join(parts)}{script}</body></html>")
