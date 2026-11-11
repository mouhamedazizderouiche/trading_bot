from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.strategy.models import Strategy


async def create_strategy(
    session: AsyncSession,
    *,
    name: str,
    description: str | None,
) -> Strategy:
    strategy = Strategy(name=name, description=description)
    session.add(strategy)
    await session.flush()
    return strategy


async def get_strategy(
    session: AsyncSession,
    *,
    strategy_id: int,
) -> Strategy | None:
    return await session.get(Strategy, strategy_id)


async def get_strategy_for_update(
    session: AsyncSession,
    *,
    strategy_id: int,
) -> Strategy | None:
    result = await session.scalars(
        select(Strategy)
        .where(Strategy.id == strategy_id)
        .with_for_update()
    )
    return result.one_or_none()


async def list_strategies(
    session: AsyncSession,
) -> list[Strategy]:
    result = await session.scalars(
        select(Strategy).order_by(Strategy.id)
    )
    return list(result.all())
