from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.strategy.models import StrategyVersion


async def create_strategy_version(
    session: AsyncSession,
    *,
    strategy_id: int,
    version: int,
    instrument: str,
    timeframe: str,
    configuration: dict,
) -> StrategyVersion:
    strategy_version = StrategyVersion(
        strategy_id=strategy_id,
        version=version,
        instrument=instrument,
        timeframe=timeframe,
        configuration=configuration,
    )
    session.add(strategy_version)
    await session.flush()
    return strategy_version


async def get_next_version_number(
    session: AsyncSession,
    *,
    strategy_id: int,
) -> int:
    current_version = await session.scalar(
        select(func.max(StrategyVersion.version)).where(
            StrategyVersion.strategy_id == strategy_id
        )
    )
    return (current_version or 0) + 1


async def get_strategy_version(
    session: AsyncSession,
    *,
    strategy_id: int,
    version: int,
) -> StrategyVersion | None:
    result = await session.scalars(
        select(StrategyVersion).where(
            StrategyVersion.strategy_id == strategy_id,
            StrategyVersion.version == version,
        )
    )
    return result.one_or_none()


async def list_strategy_versions(
    session: AsyncSession,
    *,
    strategy_id: int,
) -> list[StrategyVersion]:
    result = await session.scalars(
        select(StrategyVersion)
        .where(StrategyVersion.strategy_id == strategy_id)
        .order_by(StrategyVersion.version.desc())
    )
    return list(result.all())
