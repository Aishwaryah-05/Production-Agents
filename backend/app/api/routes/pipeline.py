"""Routes for the visible 9-step production planning pipeline."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...agents.registry import get_agent
from ...engines.planning import check_inputs_readiness
from ...services import pipeline_service
from .planning import PlanIn

router = APIRouter(prefix="/api/planning/pipeline", tags=["pipeline"])


class DecisionIn(BaseModel):
    by: str = ""
    note: str = ""


@router.get("/readiness")
def readiness():
    """Step 1 readiness check without executing the pipeline."""
    return check_inputs_readiness()


@router.post("/run")
def run_pipeline(body: PlanIn):
    params = body.model_dump(exclude_none=True)
    try:
        return pipeline_service.start_pipeline(params, trigger="manual")
    except pipeline_service.PipelineConflictError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/runs")
def runs(limit: int = 20):
    return pipeline_service.list_pipeline_runs(limit)


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    r = pipeline_service.get_pipeline_run(run_id)
    if not r:
        raise HTTPException(404, "Pipeline run not found")
    return r


@router.post("/runs/{run_id}/approve")
def approve(run_id: str, body: DecisionIn):
    try:
        return pipeline_service.approve_pipeline_run(run_id, body.by, body.note)
    except KeyError as e:
        raise HTTPException(404, "Pipeline run not found") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/runs/{run_id}/reject")
def reject(run_id: str, body: DecisionIn):
    try:
        return pipeline_service.reject_pipeline_run(run_id, body.by, body.note)
    except KeyError as e:
        raise HTTPException(404, "Pipeline run not found") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/runs/{run_id}/steps/{step_key}/explain")
def explain_step(run_id: str, step_key: str):
    r = pipeline_service.get_pipeline_run(run_id)
    if not r:
        raise HTTPException(404, "Pipeline run not found")
    step = next((s for s in r.get("steps", []) if s["key"] == step_key), None)
    if not step:
        raise HTTPException(404, f"Step '{step_key}' not found")
    fallback = [step.get("summary") or f"Step {step['title']} is {step['status']}"] + list(step.get("warnings") or [])
    payload = {
        "step": step["key"],
        "title": step["title"],
        "status": step["status"],
        "summary": step.get("summary"),
        "metrics": step.get("metrics"),
        "warnings": step.get("warnings"),
        "sample_details": (step.get("details") or [])[:12],
    }
    text, mode = get_agent("planning").narrate(f"pipeline step '{step['title']}'", payload, fallback)
    return {"text": text, "mode": mode}
