import asyncio
from collections import deque
import time

from app.api.dependencies import get_current_admin
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.strategy.schemas import (
    StrategyCreate,
    StrategyRead,
    StrategyStatusUpdate,
    StrategyVersionCreate,
    StrategyVersionRead,
    StrategySignalEvaluate,
    StrategySignalRead,
)
from app.domains.strategy.services import (
    StrategyNotFoundError,
    StrategyValidationError,
    create_strategy,
    create_strategy_version,
    get_strategy,
    get_strategy_version,
    list_strategies,
    list_strategy_versions,
    update_strategy_status,
    evaluate_strategy_version,
    get_strategy_signal_history,
)
from app.infrastructure.database.session import get_db
from app.domains.market_data.repositories import list_latest_candles
from app.domains.strategy.schemas.strategy import (
    StrategyBacktestRequest,
    StrategyParseRequest,
)
from app.domains.strategy.services.backtest_engine import (
    BacktestOptions,
    run_deterministic_backtest,
)
from app.domains.strategy.services.configuration import (
    StrategyConfigurationError,
    required_candles_for_configuration,
)
from app.domains.strategy.services.discovery_catalog import (
    generate_xauusd_benchmark_candles,
    get_discovery_catalog,
)
from app.domains.strategy.services.rule_parser import parse_prompt_to_strategy
from app.domains.strategy.services.signal_evaluator import StrategyEvaluationError
from app.domains.strategy.services.s3e_live_evaluator import evaluate_s3e_live


router = APIRouter(dependencies=[Depends(get_current_admin)],
    prefix="/api/v1/strategies",
    tags=["Strategies"],
)


def _raise_strategy_http_error(exc: Exception) -> None:
    if isinstance(exc, StrategyNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, StrategyValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    raise exc


@router.get("/s3e/live-evaluation")
async def get_s3e_live_evaluation_endpoint(
    source: str = Query(default="mt5", min_length=1, max_length=64),
    session: AsyncSession = Depends(get_db),
):
    return await evaluate_s3e_live(session, instrument="XAUUSD", source=source)


@router.get("/discovery")
async def get_discovery_strategies_endpoint(
    q: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=32),
    timeframe: str | None = Query(default=None, max_length=16),
):
    items = get_discovery_catalog()
    if q:
        needle = q.strip().lower()
        items = [
            item
            for item in items
            if needle in item["name"].lower()
            or needle in item["description"].lower()
            or needle in item["instrument"].lower()
            or needle in item["category"].lower()
            or needle in item["creator"].lower()
        ]
    if category and category.lower() != "all":
        cat = category.strip().lower()
        items = [item for item in items if item["category"].lower() == cat]
    if timeframe and timeframe.lower() != "all":
        tf = timeframe.strip().upper()
        items = [item for item in items if item["timeframe"].upper() == tf]
    return items


@router.post("/studio/parse")
async def parse_strategy_prompt_endpoint(payload: StrategyParseRequest):
    return parse_prompt_to_strategy(payload.prompt)


_BACKTEST_RATE_WINDOW_SEC = 60.0
_BACKTEST_MAX_RUNS = 20
_BACKTEST_RUNS_BY_IP: dict[str, deque[float]] = {}


def _check_backtest_rate_limit(client_ip: str) -> None:
    now_m = time.monotonic()
    q = _BACKTEST_RUNS_BY_IP.setdefault(client_ip, deque())
    while q and (now_m - q[0]) > _BACKTEST_RATE_WINDOW_SEC:
        q.popleft()
    if len(q) >= _BACKTEST_MAX_RUNS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Backtest rate limit reached (max 20/min). Please wait a moment.",
        )
    q.append(now_m)


_TF_TO_DB = {
    "M1": "1m",
    "1M": "1m",
    "M5": "5m",
    "5M": "5m",
    "M15": "15m",
    "15M": "15m",
    "M30": "30m",
    "30M": "30m",
    "H1": "1h",
    "1H": "1h",
    "H4": "4h",
    "4H": "4h",
    "D1": "1d",
    "1D": "1d",
}


@router.post("/studio/backtest")
async def run_studio_backtest_endpoint(
    payload: StrategyBacktestRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_backtest_rate_limit(client_ip)

    instrument = payload.instrument.strip().upper()
    timeframe = payload.timeframe.strip().upper()
    db_timeframe = _TF_TO_DB.get(timeframe, timeframe.lower())

    try:
        needed = required_candles_for_configuration(payload.configuration) + 5
    except StrategyConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    db_candles = await list_latest_candles(
        session,
        instrument=instrument,
        timeframe=db_timeframe,
        source=payload.source,
        limit=max(payload.candle_limit, needed),
    )

    if len(db_candles) >= needed:
        candles = db_candles
        data_mode = "database"
        used_source = payload.source
    elif payload.use_benchmark_fallback:
        candles = generate_xauusd_benchmark_candles(
            timeframe=timeframe,
            count=max(payload.candle_limit, needed + 120, 360),
            seed=42,
        )
        data_mode = "benchmark_sample"
        used_source = "xau_benchmark"
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Insufficient stored candles for {instrument} {timeframe} "
                f"from source '{payload.source}': need {needed}, found {len(db_candles)}."
            ),
        )

    options = BacktestOptions(
        initial_equity=payload.initial_equity,
        risk_per_trade_pct=payload.risk_per_trade_pct,
        spread_dollars=payload.spread_dollars,
        commission_per_oz=payload.commission_per_oz,
        slippage_dollars=payload.slippage_dollars,
    )

    try:
        return await asyncio.to_thread(
            run_deterministic_backtest,
            configuration=payload.configuration,
            candles=candles,
            instrument=instrument,
            timeframe=timeframe,
            options=options,
            data_mode=data_mode,
            source=used_source,
        )
    except (StrategyConfigurationError, StrategyEvaluationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


_RETIRED_PAPER_DETAIL = (
    "Legacy paper_trades endpoints were retired in Baseline v1.1. "
    "Use Mode 2 MT5 Demo sessions (/api/v1/sessions/*) instead."
)


@router.get("/paper/portfolio")
async def get_paper_portfolio_endpoint():
    raise HTTPException(status_code=status.HTTP_410_GONE, detail=_RETIRED_PAPER_DETAIL)


@router.post("/paper/step")
async def step_paper_engine_endpoint():
    raise HTTPException(status_code=status.HTTP_410_GONE, detail=_RETIRED_PAPER_DETAIL)


@router.post("/paper/simulate-open")
async def simulate_open_paper_trade_endpoint():
    raise HTTPException(status_code=status.HTTP_410_GONE, detail=_RETIRED_PAPER_DETAIL)


@router.post("/paper/close")
async def close_paper_trade_endpoint():
    raise HTTPException(status_code=status.HTTP_410_GONE, detail=_RETIRED_PAPER_DETAIL)


@router.post(
    "",
    response_model=StrategyRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_strategy_endpoint(
    payload: StrategyCreate,
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            strategy = await create_strategy(
                session,
                name=payload.name,
                description=payload.description,
            )
        return strategy
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)


@router.get("", response_model=list[StrategyRead])
async def list_strategies_endpoint(
    session: AsyncSession = Depends(get_db),
):
    return await list_strategies(session)


@router.get("/{strategy_id}", response_model=StrategyRead)
async def get_strategy_endpoint(
    strategy_id: int = Path(gt=0, le=2147483647),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await get_strategy(session, strategy_id=strategy_id)
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)


@router.patch(
    "/{strategy_id}/status",
    response_model=StrategyRead,
)
async def update_strategy_status_endpoint(
    payload: StrategyStatusUpdate,
    strategy_id: int = Path(gt=0, le=2147483647),
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            strategy = await update_strategy_status(
                session,
                strategy_id=strategy_id,
                status=payload.status,
            )
        return strategy
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)


@router.post(
    "/{strategy_id}/versions",
    response_model=StrategyVersionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_strategy_version_endpoint(
    payload: StrategyVersionCreate,
    strategy_id: int = Path(gt=0, le=2147483647),
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            strategy_version = await create_strategy_version(
                session,
                strategy_id=strategy_id,
                instrument=payload.instrument,
                timeframe=payload.timeframe,
                configuration=payload.configuration,
            )
        return strategy_version
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)


@router.get(
    "/{strategy_id}/versions",
    response_model=list[StrategyVersionRead],
)
async def list_strategy_versions_endpoint(
    strategy_id: int = Path(gt=0, le=2147483647),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await list_strategy_versions(
            session,
            strategy_id=strategy_id,
        )
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)


@router.get(
    "/{strategy_id}/versions/{version}",
    response_model=StrategyVersionRead,
)
async def get_strategy_version_endpoint(
    strategy_id: int = Path(gt=0, le=2147483647),
    version: int = Path(gt=0, le=2147483647),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await get_strategy_version(
            session,
            strategy_id=strategy_id,
            version=version,
        )
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)


@router.post(
    "/{strategy_id}/versions/{version}/evaluate",
    response_model=StrategySignalRead,
    status_code=status.HTTP_200_OK,
)
async def evaluate_strategy_version_endpoint(
    payload: StrategySignalEvaluate,
    strategy_id: int = Path(gt=0, le=2147483647),
    version: int = Path(gt=0, le=2147483647),
    session: AsyncSession = Depends(get_db),
):
    try:
        async with session.begin():
            signal = await evaluate_strategy_version(
                session,
                strategy_id=strategy_id,
                version=version,
                source=payload.source,
            )
        return signal
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)
    except StrategyEvaluationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/{strategy_id}/signals",
    response_model=list[StrategySignalRead],
)
async def get_strategy_signal_history_endpoint(
    strategy_id: int = Path(gt=0, le=2147483647),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(
        default=None,
        min_length=3,
        max_length=4,
        pattern=r"^(BUY|SELL|HOLD)$",
    ),
    session: AsyncSession = Depends(get_db),
):
    try:
        return await get_strategy_signal_history(
            session,
            strategy_id=strategy_id,
            limit=limit,
            offset=offset,
            action=action,
        )
    except (StrategyValidationError, StrategyNotFoundError) as exc:
        _raise_strategy_http_error(exc)
