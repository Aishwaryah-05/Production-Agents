import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import defer

from ...core.config import settings
from ...core.database import AlertAck, CycleRun, IntegrationEvent, PipelineRun, PlanRun, SessionLocal, engine
from ...data import repository
from ...llm.domo_llm import ping
from ...services import settings_service

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health():
    db_ok = True
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {"ok": db_ok, "database": db_ok, "llm_mode": "domo" if settings.llm_enabled else "offline",
            "app": settings.app_name}


@router.get("/connectors")
def connectors():
    """Live status of the database connector. Never returns credentials, only host and database name."""
    url = engine.url
    host = url.host or ""
    out = {
        "key": "neon", "name": "Neon PostgreSQL", "kind": "Database",
        "provider": "Neon" if host.endswith("neon.tech") else "PostgreSQL",
        "host": host, "database": url.database, "connected": False,
        "latency_ms": None, "server_version": None, "table_count": None, "checked_at": None,
        "error": None,
    }
    try:
        with engine.connect() as c:
            started = time.perf_counter()  # round-trip time only, excluding connection setup
            c.execute(text("SELECT 1"))
            out["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
            out["server_version"] = c.execute(text("SHOW server_version")).scalar()
            out["table_count"] = c.execute(text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') AND table_type = 'BASE TABLE'"
            )).scalar()
            out["connected"] = True
    except Exception as e:  # noqa: BLE001
        out["error"] = type(e).__name__
    out["checked_at"] = datetime.now(timezone.utc).isoformat()
    return {"connectors": [out]}


@router.get("/cache")
def cache():
    """Status of the in-memory data cache (rows and age per entity)."""
    return repository.cache_status()


@router.get("/activity")
def activity(agent: str | None = None, limit: int = 40):
    """Recent actions across the app, newest first: pipeline runs and steps, closed-loop runs,
    plans saved or published, inbound events from other teams and alert acknowledgements."""
    items: list[dict] = []
    with SessionLocal() as s:
        for r in s.scalars(select(PipelineRun).order_by(PipelineRun.created_at.desc()).limit(10)).all():
            items.append({"at": r.created_at, "agent": "planning", "kind": "pipeline",
                          "title": f"Planning pipeline started ({r.trigger})", "status": r.status, "ref": r.id})
            for st in r.steps or []:
                if st.get("finished_at") and st.get("status") not in ("WAITING", "SKIPPED"):
                    items.append({"at": _ts(st["finished_at"]), "agent": "planning", "kind": "step",
                                  "title": st.get("title"), "detail": st.get("summary"), "status": st.get("status"),
                                  "ref": r.id})
            if r.approved_by:
                items.append({"at": _ts(next((st.get("finished_at") for st in r.steps or [] if st.get("key") == "approval"), None))
                              or r.created_at, "agent": "planning", "kind": "decision",
                              "title": f"Plan {r.status.lower()} by {r.approved_by}", "detail": r.note, "status": r.status,
                              "ref": r.id})
        for r in s.scalars(select(CycleRun).order_by(CycleRun.created_at.desc()).limit(5)).all():
            items.append({"at": r.created_at, "agent": "cycle", "kind": "cycle", "title": "Closed-loop agent run",
                          "status": r.status, "ref": r.id})
            for st in r.steps or []:
                if st.get("finished_at") and st.get("status") not in ("WAITING", "SKIPPED"):
                    items.append({"at": _ts(st["finished_at"]), "agent": st.get("agent"), "kind": "cycle_step",
                                  "title": st.get("title"), "detail": st.get("summary"), "status": st.get("status"),
                                  "ref": r.id})
        for p in s.scalars(select(PlanRun).options(defer(PlanRun.result)).order_by(PlanRun.created_at.desc()).limit(10)).all():
            k = p.kpis or {}
            items.append({"at": p.created_at, "agent": "planning", "kind": "plan",
                          "title": f"Plan saved ({p.status.lower()})",
                          "detail": f"{k.get('orders_scheduled')} of {k.get('orders_total')} orders, {k.get('on_time_pct')}% on time",
                          "status": p.status, "ref": p.id})
        for e in s.scalars(select(IntegrationEvent).order_by(IntegrationEvent.created_at.desc()).limit(10)).all():
            items.append({"at": e.created_at, "agent": "planning", "kind": "inbound",
                          "title": f"New {e.entity.replace('_', ' ')} from {e.source}", "detail": e.message,
                          "status": "RECEIVED", "ref": str(e.id)})
        for a in s.scalars(select(AlertAck).order_by(AlertAck.acked_at.desc()).limit(10)).all():
            items.append({"at": a.acked_at, "agent": "monitoring", "kind": "ack", "title": "Alert acknowledged",
                          "detail": a.note or (f"by {a.acked_by}" if a.acked_by else None), "status": "DONE",
                          "ref": a.alert_id})
    if agent:
        items = [i for i in items if i["agent"] in (agent, "cycle")]
    items = [i for i in items if i["at"]]
    items.sort(key=lambda i: i["at"], reverse=True)
    for i in items:
        i["at"] = i["at"].isoformat(timespec="seconds")
    return items[:limit]


def _ts(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return None


@router.get("/llm/ping")
def llm_ping():
    return ping()


@router.get("/settings")
def get_all():
    return settings_service.get_settings()


@router.put("/settings/{section}")
def put(section: str, values: dict):
    try:
        return settings_service.update_settings(section, values)
    except KeyError as e:
        raise HTTPException(404, "Unknown section") from e


@router.post("/settings/{section}/reset")
def reset(section: str):
    return settings_service.reset_settings(section)
