from fastapi import APIRouter

from ...services.overview_service import filter_options, overview

router = APIRouter(prefix="/api/overview", tags=["overview"])


@router.get("/filters")
def filters():
    """Lines, shifts and dates the overview can be filtered by."""
    return filter_options()


@router.get("/summary")
def summary(date_from: str | None = None, date_to: str | None = None, line_id: str | None = None,
            shift_id: str | None = None):
    """Planning, monitoring and OEE for one date range, shift and line."""
    return overview(date_from, date_to, line_id, shift_id)
