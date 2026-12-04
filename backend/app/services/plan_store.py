"""Persist plan runs and publish the approved plan to shared tables for other teams."""
import datetime as dt

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import defer

from ..core.config import T
from ..core.database import PlanRun, SessionLocal, engine


def save_plan(params: dict, result: dict) -> PlanRun:
    with SessionLocal() as s:
        run = PlanRun(params=params, kpis=result["kpis"], result=result)
        s.add(run)
        s.commit()
        return run


def list_plans(limit: int = 20) -> list[dict]:
    with SessionLocal() as s:
        # Each result is hundreds of KB; the list only needs the header fields.
        rows = s.scalars(select(PlanRun).options(defer(PlanRun.result)).order_by(PlanRun.created_at.desc()).limit(limit)).all()
        return [{"id": r.id, "created_at": r.created_at.isoformat(), "status": r.status, "params": r.params, "kpis": r.kpis}
                for r in rows]


def get_plan(plan_id: str | None = None) -> PlanRun | None:
    """Specific plan, or the latest PUBLISHED one, or the latest one."""
    with SessionLocal() as s:
        if plan_id:
            return s.get(PlanRun, plan_id)
        pub = s.scalars(select(PlanRun).where(PlanRun.status == "PUBLISHED").order_by(PlanRun.created_at.desc())).first()
        return pub or s.scalars(select(PlanRun).order_by(PlanRun.created_at.desc())).first()


_results: dict[str, dict] = {}   # plan results never change after saving, so they can be kept in memory


def latest_plan_header() -> dict | None:
    """Id, status and created time of the latest PUBLISHED plan, else the latest plan, without its large result."""
    with SessionLocal() as s:
        q = select(PlanRun).options(defer(PlanRun.result)).order_by(PlanRun.created_at.desc())
        r = s.scalars(q.where(PlanRun.status == "PUBLISHED")).first() or s.scalars(q).first()
        return {"id": r.id, "status": r.status, "created_at": r.created_at.isoformat()} if r else None


def plan_result(plan_id: str) -> dict | None:
    if plan_id not in _results:
        with SessionLocal() as s:
            r = s.get(PlanRun, plan_id)
            if not r:
                return None
            if len(_results) > 20:
                _results.pop(next(iter(_results)))
            _results[plan_id] = r.result
    return _results[plan_id]


def delete_plan(plan_id: str) -> None:
    _results.pop(plan_id, None)
    with SessionLocal() as s:
        r = s.get(PlanRun, plan_id)
        if r:
            s.delete(r)
            s.commit()


def publish_plan(plan_id: str) -> dict:
    """Mark the plan PUBLISHED and write schedule / material / labour tables (pa_out_*) into the shared DB."""
    with SessionLocal() as s:
        run = s.get(PlanRun, plan_id)
        if not run:
            raise KeyError(plan_id)
        for other in s.scalars(select(PlanRun).where(PlanRun.status == "PUBLISHED")).all():
            other.status = "SUPERSEDED"
        run.status = "PUBLISHED"
        s.commit()
        res = run.result
    now = dt.datetime.utcnow()
    counts = {}
    for name, rows in (("out_production_schedule", res.get("schedule", [])),
                       ("out_order_plan", [{k: v for k, v in o.items() if k != "stages"} for o in res.get("orders", [])]),
                       ("out_material_requirements", res.get("material_summary", [])),
                       ("out_material_shortages", res.get("material_shortages", [])),
                       ("out_labour_requirements", res.get("labour", {}).get("by_shift", []))):
        df = pd.DataFrame(rows)
        if df.empty:
            df = pd.DataFrame({"plan_id": []})
        df.insert(0, "plan_id", plan_id) if "plan_id" not in df else None
        df["published_at"] = now
        df.to_sql(T(name), engine, if_exists="replace", index=False)
        counts[T(name)] = len(df)
    return counts
