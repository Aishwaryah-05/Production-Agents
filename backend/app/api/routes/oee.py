from fastapi import APIRouter, HTTPException

from ...agents.registry import get_agent
from ...data.repository import MissingEntity
from ...engines.oee import oee_summary, publish_daily

router = APIRouter(prefix="/api/oee", tags=["oee"])


@router.get("/summary")
def summary(date_from: str | None = None, date_to: str | None = None, line_id: str | None = None,
            plant_id: str | None = None, shift_id: str | None = None):
    try:
        return oee_summary(date_from, date_to, line_id, plant_id, shift_id)
    except MissingEntity as e:
        raise HTTPException(409, str(e)) from e


@router.post("/publish")
def publish(date_from: str | None = None, date_to: str | None = None):
    return {"ok": True, "rows": publish_daily(date_from, date_to)}


@router.post("/insight")
def insight(date_from: str | None = None, date_to: str | None = None, line_id: str | None = None):
    r = oee_summary(date_from, date_to, line_id)
    data = {k: r.get(k) for k in ("range", "overall", "by_line", "by_shift", "six_big_losses", "insights")}
    text, mode = get_agent("oee").narrate("OEE performance", data, r.get("insights", []))
    return {"text": text, "mode": mode}
