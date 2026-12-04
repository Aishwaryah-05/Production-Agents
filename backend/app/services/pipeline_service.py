"""Pipeline orchestration service: 9-step planning pipeline, debounced auto-runs, and watcher."""
from __future__ import annotations

import asyncio
import copy
import datetime as dt
import logging
import threading
import time
import uuid
from typing import Callable

from sqlalchemy import select

from ..core.database import IntegrationEvent, PipelineRun, SessionLocal, utcnow
from ..data.repository import date_bounds, entity_row_count
from ..engines.planning import (
    REQUIRED_INPUT_ENTITIES,
    PlanContext,
    build_plan_result,
    compute_adherence,
    step_demand,
    step_exceptions,
    step_inputs,
    step_labour,
    step_materials,
    step_rough_cut,
    step_schedule,
)
from . import plan_store
from .settings_service import get_settings

log = logging.getLogger("app.pipeline")

PIPELINE_STEP_DEFS: tuple[tuple[str, str], ...] = (
    ("inputs", "Check input readiness"),
    ("demand", "Demand consolidation"),
    ("rough_cut", "Rough-cut capacity check"),
    ("materials", "Material availability (ATP)"),
    ("schedule", "Finite-capacity scheduling"),
    ("labour", "Labour & workforce check"),
    ("exceptions", "Exceptions & recommendations"),
    ("approval", "Approval & publish"),
    ("feedback", "Plan vs actual feedback"),
)


class PipelineConflictError(Exception):
    """Raised when attempting to start a pipeline run while another is RUNNING."""


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _initial_steps() -> list[dict]:
    return [
        {
            "key": k,
            "title": t,
            "status": "WAITING",
            "started_at": None,
            "finished_at": None,
            "duration_ms": None,
            "summary": "",
            "metrics": {},
            "details": [],
            "warnings": [],
        }
        for k, t in PIPELINE_STEP_DEFS
    ]


def serialize_run(run: PipelineRun, include_details: bool = True) -> dict:
    steps = run.steps or []
    if not include_details:
        steps = [{k: v for k, v in s.items() if k != "details"} for s in steps]
    return {
        "id": run.id,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "trigger": run.trigger,
        "status": run.status,
        "params": run.params or {},
        "steps": steps,
        "plan_id": run.plan_id,
        "approved_by": run.approved_by,
        "note": run.note,
    }


def _save_steps(run_id: str, steps: list[dict], **fields) -> None:
    with SessionLocal() as s:
        run = s.get(PipelineRun, run_id)
        if not run:
            return
        run.steps = copy.deepcopy(steps)
        for k, v in fields.items():
            setattr(run, k, v)
        s.commit()


def _execute_pipeline(run_id: str, params: dict) -> None:
    base_cfg = get_settings("planning")
    cfg = base_cfg | {k: v for k, v in (params or {}).items() if v is not None and k in base_cfg}
    ctx = PlanContext(params=params or {}, cfg=cfg)
    steps = _initial_steps()
    exec_funcs: list[tuple[int, Callable[[PlanContext], dict]]] = [
        (0, step_inputs),
        (1, step_demand),
        (2, step_rough_cut),
        (3, step_materials),
        (4, step_schedule),
        (5, step_labour),
        (6, step_exceptions),
    ]

    for idx, fn in exec_funcs:
        steps[idx]["status"] = "RUNNING"
        steps[idx]["started_at"] = _now_iso()
        _save_steps(run_id, steps)
        t0 = time.perf_counter()
        try:
            out = fn(ctx)
            dur = round((time.perf_counter() - t0) * 1000, 1)
            steps[idx].update({
                "status": out.get("status", "DONE"),
                "finished_at": _now_iso(),
                "duration_ms": dur,
                "summary": out.get("summary", ""),
                "metrics": out.get("metrics", {}),
                "details": out.get("details", []),
                "warnings": out.get("warnings", []),
            })
            if "purchase_actions" in out:
                steps[idx]["purchase_actions"] = out["purchase_actions"]
            _save_steps(run_id, steps)
        except Exception as e:  # noqa: BLE001
            dur = round((time.perf_counter() - t0) * 1000, 1)
            steps[idx].update({
                "status": "FAILED",
                "finished_at": _now_iso(),
                "duration_ms": dur,
                "summary": str(e)[:400],
                "warnings": [str(e)],
            })
            for rest in range(idx + 1, len(steps)):
                steps[rest]["status"] = "SKIPPED"
                steps[rest]["summary"] = f"Skipped because '{steps[idx]['key']}' failed."
            _save_steps(run_id, steps, status="FAILED")
            return

    # Save plan & move to human approval (step 8)
    result = build_plan_result(ctx)
    plan = plan_store.save_plan(params or {}, result)
    steps[7].update({
        "status": "AWAITING_APPROVAL",
        "started_at": _now_iso(),
        "summary": f"Ready for review: {len(ctx.exceptions)} exception(s), {ctx.kpis.get('on_time_pct')}% on time",
        "metrics": {
            "exceptions": len(ctx.exceptions),
            "on_time_pct": ctx.kpis.get("on_time_pct"),
            "orders_scheduled": ctx.kpis.get("orders_scheduled"),
            "orders_total": ctx.kpis.get("orders_total"),
            "plan_id": plan.id,
        },
        "details": ctx.exceptions[:20],
    })
    steps[8]["summary"] = "Waiting for approval & publish"
    _save_steps(run_id, steps, status="AWAITING_APPROVAL", plan_id=plan.id)


def start_pipeline(params: dict | None = None, trigger: str = "manual", sync: bool = False) -> dict:
    """Create a pipeline run and execute it in a background thread (or synchronously when sync=True)."""
    params = {k: v for k, v in (params or {}).items() if v is not None}
    with SessionLocal() as s:
        running = s.scalars(select(PipelineRun).where(PipelineRun.status == "RUNNING")).first()
        if running:
            raise PipelineConflictError(f"Pipeline run {running.id} is already RUNNING.")
        run = PipelineRun(
            id=str(uuid.uuid4()),
            created_at=utcnow(),
            trigger=trigger,
            status="RUNNING",
            params=params,
            steps=_initial_steps(),
        )
        s.add(run)
        s.commit()
        run_id = run.id
        out = serialize_run(run)

    if sync:
        _execute_pipeline(run_id, params)
        return get_pipeline_run(run_id) or out

    t = threading.Thread(target=_execute_pipeline, args=(run_id, params), daemon=True, name=f"pipeline-{run_id[:8]}")
    t.start()
    return out


def list_pipeline_runs(limit: int = 20) -> list[dict]:
    with SessionLocal() as s:
        rows = s.scalars(select(PipelineRun).order_by(PipelineRun.created_at.desc()).limit(limit)).all()
        return [serialize_run(r, include_details=False) for r in rows]


def get_pipeline_run(run_id: str | None = None) -> dict | None:
    with SessionLocal() as s:
        if not run_id or run_id == "latest":
            run = s.scalars(select(PipelineRun).order_by(PipelineRun.created_at.desc())).first()
        else:
            run = s.get(PipelineRun, run_id)
        return serialize_run(run) if run else None


def approve_pipeline_run(run_id: str, by: str = "", note: str = "") -> dict:
    with SessionLocal() as s:
        run = s.get(PipelineRun, run_id)
        if not run:
            raise KeyError(run_id)
        if run.status != "AWAITING_APPROVAL":
            raise ValueError(f"Cannot approve run in status '{run.status}'.")
        if not run.plan_id:
            raise ValueError("Run has no linked plan to publish.")
        plan_id = run.plan_id
        steps = copy.deepcopy(run.steps or _initial_steps())

    tables = plan_store.publish_plan(plan_id)
    approver = (by or "").strip() or "Planner"
    now = _now_iso()
    steps[7].update({
        "status": "DONE",
        "finished_at": now,
        "summary": f"Approved and published by {approver}" + (f" ({note})" if note else ""),
        "metrics": {**steps[7].get("metrics", {}), "approved_by": approver, "note": note, "tables": tables},
    })

    # Step 9: feedback (plan vs actual adherence)
    steps[8]["status"] = "RUNNING"
    steps[8]["started_at"] = now
    t0 = time.perf_counter()
    plan = plan_store.get_plan(plan_id)
    rows, summary = compute_adherence(plan.result.get("schedule", []) if plan else [])
    dur = round((time.perf_counter() - t0) * 1000, 1)
    if summary.get("waiting"):
        steps[8].update({
            "status": "DONE",
            "finished_at": _now_iso(),
            "duration_ms": dur,
            "summary": summary.get("message", "Waiting for production data"),
            "metrics": summary,
            "details": [],
        })
    else:
        steps[8].update({
            "status": "DONE",
            "finished_at": _now_iso(),
            "duration_ms": dur,
            "summary": f"Overall adherence {summary.get('overall_adherence_pct')}% across {summary.get('rows_matched')} line-days",
            "metrics": summary,
            "details": rows,
        })

    _save_steps(run_id, steps, status="PUBLISHED", approved_by=approver, note=note or None)
    return get_pipeline_run(run_id)


def reject_pipeline_run(run_id: str, by: str = "", note: str = "") -> dict:
    with SessionLocal() as s:
        run = s.get(PipelineRun, run_id)
        if not run:
            raise KeyError(run_id)
        if run.status != "AWAITING_APPROVAL":
            raise ValueError(f"Cannot reject run in status '{run.status}'.")
        steps = copy.deepcopy(run.steps or _initial_steps())

    reviewer = (by or "").strip() or "Planner"
    now = _now_iso()
    steps[7].update({
        "status": "FAILED",
        "finished_at": now,
        "summary": f"Rejected by {reviewer}" + (f": {note}" if note else ""),
        "metrics": {**steps[7].get("metrics", {}), "rejected_by": reviewer, "note": note},
    })
    steps[8].update({"status": "SKIPPED", "summary": "Skipped because plan was rejected."})
    _save_steps(run_id, steps, status="REJECTED", approved_by=reviewer, note=note or None)
    return get_pipeline_run(run_id)


# --------------------------------------------------------------------------- Debounced auto-run & watcher
class DebouncedTrigger:
    """Coalesces bursts of inbound integration events into a single pipeline run."""

    def __init__(self, on_fire: Callable[[str], None]):
        self._on_fire = on_fire
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._last_source: str = "integration"

    def trigger(self, source: str, delay_seconds: float) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._last_source = source or "integration"
            delay = max(0.01, float(delay_seconds))
            t = threading.Timer(delay, self._fire)
            t.daemon = True
            self._timer = t
            t.start()

    def cancel(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def _fire(self) -> None:
        with self._lock:
            src = self._last_source
            self._timer = None
        self._on_fire(src)


def _fire_auto_run(source: str) -> None:
    try:
        run = start_pipeline({}, trigger=f"auto:{source}")
        log.info("Auto-triggered pipeline run %s from %s", run["id"], source)
    except PipelineConflictError:
        log.info("Skipped auto-run from %s: another run is already RUNNING.", source)
    except Exception:  # noqa: BLE001
        log.exception("Failed auto-triggered pipeline run from %s", source)


debouncer = DebouncedTrigger(_fire_auto_run)


def record_integration_event(source: str, entity: str, message: str | None = None) -> dict:
    """Persist an inbound integration event and schedule an auto-run if enabled."""
    cfg = get_settings("planning")
    auto_enabled = bool(cfg.get("auto_run_on_input", False))
    debounce_min = float(cfg.get("auto_run_debounce_minutes", 5))
    with SessionLocal() as s:
        ev = IntegrationEvent(source=source, entity=entity, message=message)
        s.add(ev)
        s.commit()
        ev_id = ev.id
    if auto_enabled:
        debouncer.trigger(source, debounce_min * 60.0)
    return {
        "event_id": ev_id,
        "source": source,
        "entity": entity,
        "auto_run_scheduled": auto_enabled,
        "debounce_minutes": debounce_min if auto_enabled else None,
    }


def _required_fingerprint() -> tuple:
    fp = []
    for ent in sorted(REQUIRED_INPUT_ENTITIES):
        cnt = entity_row_count(ent)
        _, hi = date_bounds(ent)
        fp.append((ent, cnt, str(hi)))
    return tuple(fp)


async def watch_loop() -> None:
    """Optional background watcher that triggers a pipeline run when required inputs change."""
    last_fp = None
    try:
        while True:
            cfg = get_settings("planning")
            interval_min = float(cfg.get("watch_interval_minutes") or 0)
            if interval_min <= 0:
                await asyncio.sleep(15)
                continue
            try:
                fp = await asyncio.to_thread(_required_fingerprint)
                if last_fp is not None and fp != last_fp:
                    await asyncio.to_thread(_fire_auto_run, "watcher")
                last_fp = fp
            except Exception:  # noqa: BLE001
                log.exception("Watcher fingerprint check failed")
            await asyncio.sleep(max(5.0, interval_min * 60.0))
    except asyncio.CancelledError:
        debouncer.cancel()
        raise
