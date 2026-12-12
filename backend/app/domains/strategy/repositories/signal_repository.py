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
    fast_sma=None,
    slow_sma=None,
    previous_fast_sma=None,
    previous_slow_sma=None,
    indicators: dict | None = None,
    proposed_stop_loss=None,
    evaluated_at,
    reason: str,
) -> tuple[StrategySignalRecord, bool]:
    """
    Insert one signal, using the database unique constraint as the
    concurrency-safe idempotency boundary.

    Returns (signal, inserted).
    """

    merged_indicators = dict(indicators or {})
    if fast_sma is not None:
        merged_indicators.setdefault("fast_sma", str(fast_sma))
    if slow_sma is not None:
        merged_indicators.setdefault("slow_sma", str(slow_sma))
    if previous_fast_sma is not None:
        merged_indicators.setdefault("previous_fast_sma", str(previous_fast_sma))
    if previous_slow_sma is not None:
        merged_indicators.setdefault("previous_slow_sma", str(previous_slow_sma))

    statement = (
        insert(StrategySignalRecord)
        .values(
            strategy_version_id=strategy_version_id,
            candle_id=candle_id,
            action=action,
            indicators=merged_indicators,
            proposed_stop_loss=proposed_stop_loss,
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
