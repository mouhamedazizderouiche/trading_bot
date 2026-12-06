import asyncio
from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI, HTTPException

from app.api.routes.auth import router as auth_router
from app.api.routes.accounts import router as accounts_router
from app.api.routes.strategies import router as strategies_router
from app.api.routes.market_data import router as market_data_router
from app.api.routes.mt5_bridge import router as mt5_bridge_router
from app.api.routes.sessions import router as sessions_router
from app.domains.strategy.services.session_engine import tick_active_session
from app.infrastructure.database.session import AsyncSessionLocal, check_database_connection


logger = logging.getLogger("xau.session_worker")
IS_PRODUCTION = os.getenv("APP_ENV", "development").strip().lower() == "production"
SESSION_TICK_SECONDS = float(os.getenv("SESSION_TICK_SECONDS", "15"))


async def _autonomous_session_worker() -> None:
    """Background loop that ticks any RUNNING demo session automatically."""
    while True:
        try:
            async with AsyncSessionLocal() as db:
                async with db.begin():
                    await tick_active_session(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Autonomous session worker tick skipped: %s", exc)
        await asyncio.sleep(SESSION_TICK_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    worker_task = asyncio.create_task(_autonomous_session_worker())
    try:
        yield
    finally:
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="XAU Trading Platform API",
    description="Backend API for the XAU trading platform.",
    version="0.1.0",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(strategies_router)
app.include_router(market_data_router)
app.include_router(mt5_bridge_router)
app.include_router(sessions_router)


@app.get("/health/live", tags=["Health"])
async def liveness_check():
    return {"status": "alive"}


@app.get("/health", tags=["Health"])
async def health_check():
    if not await check_database_connection():
        raise HTTPException(
            status_code=503,
            detail="Service unavailable",
        )

    return {"status": "ok"}


@app.get("/", tags=["Root"])
async def root():
    return {
        "message": "Welcome to XAU Trading Platform API",
        "docs": None if IS_PRODUCTION else "/docs",
    }
