from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...agents.registry import get_agent
from ...data.repository import MissingEntity
from ...engines.monitoring import acknowledge, machine_floor, monitoring_summary

router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])


@router.get("/summary")
def summary(date_from: str | None = None, date_to: str | None = None, line_id: str | None = None,
            plant_id: str | None = None, shift_id: str | None = None):
    try:
        return monitoring_summary(date_from, date_to, line_id, plant_id, shift_id)
    except MissingEntity as e:
        raise HTTPException(409, str(e)) from e


@router.get("/live")
def live(line_id: str | None = None, plant_id: str | None = None):
    """Machine floor: every machine's state, stops and downtime, and each line's speed. Polled by the UI."""
    return machine_floor(line_id, plant_id)


class AckIn(BaseModel):
    by: str | None = None
    note: str | None = None


@router.post("/alerts/{alert_id}/ack")
def ack(alert_id: str, body: AckIn):
    acknowledge(alert_id, body.by, body.note)
    return {"ok": True}


@router.post("/insight")
def insight(date_from: str | None = None, date_to: str | None = None, line_id: str | None = None):
    r = monitoring_summary(date_from, date_to, line_id)
    data = {"range": r["range"], "kpis": r["kpis"], "deltas": r.get("deltas"), "by_line": r.get("by_line"),
            "downtime": r.get("downtime", {}).get("pareto", [])[:6], "alerts": [a["message"] for a in r.get("alerts", [])[:12]]}
    fb = [a["message"] for a in r.get("alerts", [])[:8]] or ["No alerts."]
    text, mode = get_agent("monitoring").narrate("shop-floor performance", data, fb)
    return {"text": text, "mode": mode}
