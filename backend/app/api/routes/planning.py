import io

import pandas as pd
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ...agents.registry import get_agent
from ...core.database import InboundOrder, SessionLocal
from ...data.repository import df_records, invalidate, load_entity, upsert_inbound_orders
from ...engines.common import norm_key
from ...engines.planning import run_plan
from ...services import plan_store
from ...services.settings_service import get_settings

router = APIRouter(prefix="/api/planning", tags=["planning"])


class PlanIn(BaseModel):
    start_date: str | None = None
    horizon_days: int | None = None
    plant_id: str | None = None
    efficiency_pct: float | None = None
    efficiency_source: str | None = None
    stage_overlap: bool | None = None
    material_constrained: bool | None = None
    order_ids: list[str] | None = None


@router.post("/run")
def run(body: PlanIn):
    params = body.model_dump(exclude_none=True)
    try:
        res = run_plan(params)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e)) from e
    plan = plan_store.save_plan(params, res)
    return {"id": plan.id, "created_at": plan.created_at.isoformat(), "status": plan.status, **res}


@router.get("/plans")
def plans(limit: int = 20):
    return plan_store.list_plans(limit)


@router.get("/plans/{plan_id}")
def plan(plan_id: str):
    p = plan_store.get_plan(None if plan_id == "latest" else plan_id)
    if not p:
        raise HTTPException(404, "No plan found")
    return {"id": p.id, "created_at": p.created_at.isoformat(), "status": p.status, "params": p.params, **p.result}


@router.post("/plans/{plan_id}/publish")
def publish(plan_id: str):
    try:
        return {"ok": True, "tables": plan_store.publish_plan(plan_id)}
    except KeyError as e:
        raise HTTPException(404, "Plan not found") from e


@router.delete("/plans/{plan_id}")
def delete(plan_id: str):
    plan_store.delete_plan(plan_id)
    return {"ok": True}


@router.get("/plans/{plan_id}/export/{kind}")
def export(plan_id: str, kind: str):
    p = plan_store.get_plan(None if plan_id == "latest" else plan_id)
    if not p:
        raise HTTPException(404, "No plan found")
    data = {"schedule": p.result["schedule"], "orders": [{k: v for k, v in o.items() if k != "stages"} for o in p.result["orders"]],
            "materials": p.result["material_summary"], "shortages": p.result["material_shortages"],
            "labour": p.result["labour"]["by_shift"]}.get(kind)
    if data is None:
        raise HTTPException(404, "kind must be schedule|orders|materials|shortages|labour")
    buf = io.StringIO()
    pd.DataFrame(data).to_csv(buf, index=False)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="plan_{p.id[:8]}_{kind}.csv"'})


@router.post("/plans/{plan_id}/insight")
def insight(plan_id: str):
    p = plan_store.get_plan(None if plan_id == "latest" else plan_id)
    if not p:
        raise HTTPException(404, "No plan found")
    r = p.result
    data = {"kpis": r["kpis"], "recommendations": r["recommendations"], "line_utilization": r["line_utilization"],
            "shortages": r["material_summary"][:10], "labour": r["labour"]["summary"]}
    fallback = [f"{x['title']}: {x['detail']}" for x in r["recommendations"]]
    text, mode = get_agent("planning").narrate("the production plan", data, fallback)
    return {"text": text, "mode": mode}


# ---------------------------------------------------------------- demand orders
@router.get("/orders")
def orders(only_open: bool = True):
    df = load_entity("demand_orders")
    if df.empty:
        return []
    if only_open and "status" in df:
        open_set = {norm_key(s) for s in get_settings("planning")["open_statuses"]}
        df = df[df["status"].isna() | df["status"].map(norm_key).isin(open_set)]
    with SessionLocal() as s:
        inbound = {o.order_id: o.source for o in s.query(InboundOrder).all()}
    df = df.sort_values("due_date")
    df["source"] = df["order_id"].map(lambda x: inbound.get(x, "mapped table"))
    return df_records(df)


class OrderIn(BaseModel):
    order_id: str
    product_id: str
    quantity: float
    due_date: str
    priority: str | None = "MEDIUM"
    plant_id: str | None = None
    release_date: str | None = None
    customer_id: str | None = None


@router.post("/orders")
def add_orders(body: list[OrderIn] | OrderIn):
    rows = body if isinstance(body, list) else [body]
    n = upsert_inbound_orders([r.model_dump() for r in rows], source="ui")
    return {"ok": True, "upserted": n}


@router.delete("/orders/{order_id}")
def delete_order(order_id: str):
    with SessionLocal() as s:
        o = s.get(InboundOrder, order_id)
        if not o:
            raise HTTPException(404, "Only orders added via UI/API can be deleted here")
        s.delete(o)
        s.commit()
    invalidate("demand_orders")
    return {"ok": True}
