from app.api.dependencies import get_current_admin
from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.strategy.schemas import (
    StrategyCreate,
    StrategyRead,
    StrategyStatusUpdate,
    StrategyVersionCreate,
    StrategyVersionRead,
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
)
from app.infrastructure.database.session import get_db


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
