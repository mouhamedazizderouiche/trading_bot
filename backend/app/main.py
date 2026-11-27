import os

from fastapi import FastAPI, HTTPException

from app.api.routes.auth import router as auth_router
from app.api.routes.accounts import router as accounts_router
from app.api.routes.strategies import router as strategies_router
from app.api.routes.market_data import router as market_data_router
from app.api.routes.mt5_bridge import router as mt5_bridge_router
from app.infrastructure.database.session import check_database_connection


IS_PRODUCTION = os.getenv("APP_ENV", "development").strip().lower() == "production"

app = FastAPI(
    title="XAU Trading Platform API",
    description="Backend API for the XAU trading platform.",
    version="0.1.0",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)

app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(strategies_router)
app.include_router(market_data_router)
app.include_router(mt5_bridge_router)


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
