"""FastAPI entry point.  Run:  uvicorn app.main:app --reload --port 8000  (from backend/)"""
import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import chat, cycle, data, integration, monitoring, oee, overview, pipeline, planning, system
from .core.config import settings
from .core.database import init_db
from .data import repository
from .services.pipeline_service import watch_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


async def cache_loop() -> None:
    """Keep the in-memory data cache warm so pages never wait on the database.
    Refreshes at half the TTL, which is also what makes monitoring 'continuous'."""
    if settings.data_cache_ttl_s <= 0:
        return
    while True:
        try:
            st = await asyncio.to_thread(repository.refresh_cache)
            log.info("Data cache refreshed in %ss (%d entities)", st["last_duration_s"], len(st["entities"]))
        except Exception:  # noqa: BLE001
            log.exception("Data cache refresh failed")
        await asyncio.sleep(max(15.0, settings.data_cache_ttl_s / 2))


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    log.info("DB ready. LLM mode: %s", "domo" if settings.llm_enabled else "offline")
    tasks = [asyncio.create_task(watch_loop()), asyncio.create_task(cache_loop())]
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan,
              description="Generic Production Planning, Monitoring and OEE agents (FastAPI + LangChain + Domo AI + Neon).")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["*"], allow_headers=["*"],
                   allow_credentials=True)

for r in (system.router, data.router, planning.router, pipeline.router, monitoring.router, oee.router, chat.router,
          integration.router, cycle.router, overview.router):
    app.include_router(r)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {str(exc)[:400]}"})


# Serve the built React app (frontend/dist) from the same port in production.
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        f = DIST / full_path
        return FileResponse(f if f.is_file() else DIST / "index.html")
