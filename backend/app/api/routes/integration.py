"""
Integration contract with the other teams.

INBOUND  (other teams -> us)
  POST /api/integration/demand-orders      supply chain pushes POs / orders to plan
  ...or simply map their Neon table in the Data Hub (preferred when they already write to Neon).

OUTBOUND (us -> other teams)
  GET  /api/integration/plan/schedule              production schedule of the published plan
  GET  /api/integration/plan/material-requirements for the inventory / supply chain teams
  GET  /api/integration/plan/labour                for the predictive workforce team
  GET  /api/integration/oee/daily                  daily OEE per line (maintenance / exec teams)
  GET  /api/integration/monitoring/alerts          live alerts
Published plans are also written to Neon tables pa_out_* so teams can query them with SQL.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...core.config import T
from ...data.canonical import ENTITIES
from ...data.repository import upsert_inbound_orders
from ...engines.monitoring import monitoring_summary
from ...engines.oee import oee_summary
from ...services import pipeline_service, plan_store

router = APIRouter(prefix="/api/integration", tags=["integration"])


class DemandOrder(BaseModel):
    order_id: str
    product_id: str
    quantity: float
    due_date: str
    priority: str | None = None
    plant_id: str | None = None
    release_date: str | None = None
    customer_id: str | None = None
    status: str | None = "RELEASED"


class DemandBatch(BaseModel):
    source: str = "supply_chain"
    orders: list[DemandOrder]


class IntegrationEventIn(BaseModel):
    source: str
    entity: str
    message: str | None = None


@router.post("/demand-orders")
def push_orders(body: DemandBatch):
    n = upsert_inbound_orders([o.model_dump() for o in body.orders], source=body.source)
    ev = pipeline_service.record_integration_event(
        source=body.source,
        entity="demand_orders",
        message=f"Pushed {n} demand order(s)",
    )
    return {"ok": True, "upserted": n, "event": ev, "next": "POST /api/planning/run or /api/planning/pipeline/run"}


@router.post("/events")
def push_event(body: IntegrationEventIn):
    if body.entity not in ENTITIES:
        raise HTTPException(400, f"Unknown canonical entity '{body.entity}'")
    ev = pipeline_service.record_integration_event(source=body.source, entity=body.entity, message=body.message)
    return {"ok": True, **ev}


def _plan():
    p = plan_store.get_plan()
    if not p:
        raise HTTPException(404, "No plan available yet")
    return p


@router.get("/plan/schedule")
def schedule():
    p = _plan()
    return {"plan_id": p.id, "status": p.status, "created_at": p.created_at.isoformat(),
            "orders": [{k: v for k, v in o.items() if k != "stages"} for o in p.result["orders"]],
            "schedule": p.result["schedule"]}


@router.get("/plan/material-requirements")
def materials():
    p = _plan()
    return {"plan_id": p.id, "status": p.status, "requirements": p.result["material_summary"],
            "shortages": p.result["material_shortages"]}


@router.get("/plan/labour")
def labour():
    p = _plan()
    return {"plan_id": p.id, "status": p.status, **p.result["labour"]}


@router.get("/oee/daily")
def oee_daily(date_from: str | None = None, date_to: str | None = None):
    r = oee_summary(date_from, date_to)
    return {"range": r["range"], "overall": r.get("overall"), "by_line_daily": r.get("trend_by_line", [])}


@router.get("/monitoring/alerts")
def alerts():
    r = monitoring_summary()
    return {"range": r["range"], "alerts": r.get("alerts", [])}


@router.get("/contract")
def contract():
    return {
        "inbound": {"POST /api/integration/demand-orders": DemandBatch.model_json_schema()},
        "outbound_api": ["/api/integration/plan/schedule", "/api/integration/plan/material-requirements",
                         "/api/integration/plan/labour", "/api/integration/oee/daily", "/api/integration/monitoring/alerts"],
        "outbound_tables": [T(x) for x in ("out_production_schedule", "out_order_plan", "out_material_requirements",
                                           "out_material_shortages", "out_labour_requirements", "out_oee_daily")],
    }
