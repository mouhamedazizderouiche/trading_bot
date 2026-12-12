import asyncio
from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.auth import router as auth_router
from app.api.routes.accounts import router as accounts_router
from app.api.routes.strategies import router as strategies_router
from app.api.routes.market_data import router as market_data_router
from app.api.routes.mt5_bridge import router as mt5_bridge_router
from app.api.routes.sessions import router as sessions_router
from app.domains.execution.services.auto_trading_engine import (
    reconcile_active_sessions_on_startup,
    tick_auto_trading_sessions,
)
from app.infrastructure.database.session import AsyncSessionLocal, check_database_connection


logger = logging.getLogger("xau.session_worker")
IS_PRODUCTION = os.getenv("APP_ENV", "development").strip().lower() == "production"
SESSION_TICK_SECONDS = float(os.getenv("SESSION_TICK_SECONDS", "2"))
MAX_REQUEST_BODY_BYTES = 1_048_576  # 1 MiB cap

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
]
_EXTRA_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]
ALLOWED_CORS_ORIGINS = list(dict.fromkeys(_DEFAULT_CORS_ORIGINS + _EXTRA_ORIGINS))


async def _autonomous_session_worker() -> None:
    """Background loop that ticks any RUNNING/CLOSING Mode 2 session automatically."""
    while True:
        try:
            async with AsyncSessionLocal() as db:
                await tick_auto_trading_sessions(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Autonomous session worker tick error: %s", exc)
        await asyncio.sleep(SESSION_TICK_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        async with AsyncSessionLocal() as db:
            await reconcile_active_sessions_on_startup(db)
    except Exception as exc:
        logger.warning("Startup reconciliation skipped due to transient DB error: %s", exc)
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-MT5-Bridge-Token"],
)


@app.middleware("http")
async def security_headers_and_limits_middleware(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_REQUEST_BODY_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request payload too large (max 1 MB)."},
                )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"detail": "Invalid Content-Length header."},
            )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    if request.url.path.startswith("/api/v1/auth/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response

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
