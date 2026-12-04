"""Closed-loop agent run (inputs -> plan -> monitor -> OEE -> re-plan) and its downloadable report."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response

from ...services import cycle_service, report_service

router = APIRouter(prefix="/api/cycle", tags=["cycle"])


@router.post("/run")
def run():
    try:
        return cycle_service.start_cycle("manual")
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/runs")
def runs(limit: int = 20):
    return cycle_service.list_cycles(limit)


def _get(run_id: str) -> dict:
    r = cycle_service.get_cycle(run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    return r


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    return _get(run_id)


@router.get("/runs/{run_id}/report.xlsx")
def report_xlsx(run_id: str):
    r = _get(run_id)
    return Response(report_service.excel_report(r),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="production_cycle_{r["id"][:8]}.xlsx"'})


@router.get("/runs/{run_id}/report.html", response_class=HTMLResponse)
def report_html(run_id: str, print: bool = False):  # noqa: A002 - query parameter name
    return report_service.html_report(_get(run_id), auto_print=print)
