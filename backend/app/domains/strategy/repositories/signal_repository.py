from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.strategy.models import StrategySignalRecord, StrategyVersion


async def create_signal_if_absent(
    session: AsyncSession,
    *,
    strategy_version_id: int,
    candle_id: int,
    action: str,
    fast_sma,
    slow_sma,
    previous_fast_sma,
    previous_slow_sma,
    evaluated_at,
    reason: str,
) -> tuple[StrategySignalRecord, bool]:
    """
    Insert one signal, using the database unique constraint as the
    concurrency-safe idempotency boundary.

    Returns (signal, inserted).
    """

    statement = (
        insert(StrategySignalRecord)
        .values(
            strategy_version_id=strategy_version_id,
            candle_id=candle_id,
            action=action,
            fast_sma=fast_sma,
            slow_sma=slow_sma,
            previous_fast_sma=previous_fast_sma,
            previous_slow_sma=previous_slow_sma,
            evaluated_at=evaluated_at,
            reason=reason,
        )
        .on_conflict_do_nothing(
            constraint="uq_strategy_signals_version_candle"
        )
        .returning(StrategySignalRecord.id)
    )

    inserted_id = await session.scalar(statement)

    if inserted_id is not None:
        record = await session.get(StrategySignalRecord, inserted_id)
        if record is None:
            raise RuntimeError("Inserted strategy signal could not be reloaded")
        return record, True

    existing = await session.scalar(
        select(StrategySignalRecord).where(
            StrategySignalRecord.strategy_version_id == strategy_version_id,
            StrategySignalRecord.candle_id == candle_id,
        )
    )

    if existing is None:
        raise RuntimeError(
            "Signal conflict occurred but the existing signal was not found"
        )

    return existing, False



async def list_strategy_signals(
    session: AsyncSession,
    *,
    strategy_id: int,
    limit: int,
    offset: int,
    action: str | None = None,
) -> list[StrategySignalRecord]:
    """Return a page of signals belonging to one strategy."""

    statement = (
        select(StrategySignalRecord)
        .join(
            StrategyVersion,
            StrategyVersion.id == StrategySignalRecord.strategy_version_id,
        )
        .where(StrategyVersion.strategy_id == strategy_id)
        .order_by(
            StrategySignalRecord.evaluated_at.desc(),
            StrategySignalRecord.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )

    if action is not None:
        statement = statement.where(
            StrategySignalRecord.action == action
        )

    result = await session.scalars(statement)
    return list(result.all())
