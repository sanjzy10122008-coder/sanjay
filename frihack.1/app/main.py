from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.auth import get_current_user
from app.config import APP_NAME, APP_VERSION, BASE_DIR
from app.database import init_db
from app.events import event_bus
from app.routers import (
    analytics_router,
    auth_router,
    business_router,
    crm_router,
    hr_router,
    inventory_router,
    sales_router,
    supply_router,
)
from app.seed import seed_database_if_empty

STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

def on_startup() -> None:
    init_db()
    seed_database_if_empty()


@asynccontextmanager
async def lifespan(app: FastAPI):
    on_startup()
    yield


app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)

app.include_router(auth_router.router)
app.include_router(business_router.router)
app.include_router(inventory_router.router)
app.include_router(sales_router.router)
app.include_router(crm_router.router)
app.include_router(hr_router.router)
app.include_router(supply_router.router)
app.include_router(analytics_router.router)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": APP_NAME, "version": APP_VERSION}


@app.get("/api/events/stream")
async def sse_stream(request: Request, user=Depends(get_current_user)):
    queue = event_bus.subscribe()

    async def event_generator():
        try:
            yield 'event: connected\ndata: {"status":"connected"}\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: update\ndata: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/")
def serve_index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return {"message": "INDUSTRYX API running"}
    return FileResponse(str(index_path))
