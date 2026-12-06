from app.api.dependencies import get_current_admin
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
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
from app.domains.strategy.services.signal_evaluator import StrategyEvaluationError
from app.domains.strategy.services.s3e_live_evaluator import evaluate_s3e_live
from app.domains.strategy.services.paper_trading import (
    close_open_paper_trade,
    get_paper_portfolio,
    step_paper_engine,
)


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


@router.get("/paper/portfolio")
async def get_paper_portfolio_endpoint(
    starting_capital: float = Query(default=10000.0, ge=100.0, le=10_000_000.0),
    risk_pct: float = Query(default=1.0, ge=0.1, le=5.0),
    session: AsyncSession = Depends(get_db),
):
    return await get_paper_portfolio(session, starting_capital=starting_capital, risk_pct=risk_pct)


@router.post("/paper/step")
async def step_paper_engine_endpoint(
    starting_capital: float = Query(default=10000.0, ge=100.0, le=10_000_000.0),
    risk_pct: float = Query(default=1.0, ge=0.1, le=5.0),
    session: AsyncSession = Depends(get_db),
):
    async with session.begin():
        return await step_paper_engine(
            session,
            starting_capital=starting_capital,
            risk_pct=risk_pct,
            allow_manual_entry=False,
        )


@router.post("/paper/simulate-open")
async def simulate_open_paper_trade_endpoint(
    starting_capital: float = Query(default=10000.0, ge=100.0, le=10_000_000.0),
    risk_pct: float = Query(default=1.0, ge=0.1, le=5.0),
    session: AsyncSession = Depends(get_db),
):
    async with session.begin():
        return await step_paper_engine(
            session,
            starting_capital=starting_capital,
            risk_pct=risk_pct,
            allow_manual_entry=True,
        )


@router.post("/paper/close")
async def close_paper_trade_endpoint(
    starting_capital: float = Query(default=10000.0, ge=100.0, le=10_000_000.0),
    risk_pct: float = Query(default=1.0, ge=0.1, le=5.0),
    session: AsyncSession = Depends(get_db),
):
    async with session.begin():
        return await close_open_paper_trade(
            session,
            starting_capital=starting_capital,
            risk_pct=risk_pct,
            reason="manual_close",
        )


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
