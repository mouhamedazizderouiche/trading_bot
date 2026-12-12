import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_data.repositories import list_latest_candles
from app.domains.strategy.models import StrategySignalRecord
from app.domains.strategy.repositories import (
    create_signal_if_absent,
    list_strategy_signals,
)
from app.domains.strategy.repositories.strategy_repository import (
    get_strategy_for_update,
)
from app.domains.strategy.services.configuration import (
    STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER,
    StrategyConfigurationError,
    required_candles_for_configuration,
)
from app.domains.strategy.services.signal_evaluator import (
    StrategyEvaluationError,
    evaluate_moving_average_crossover,
)
from app.domains.strategy.services.xau_strategies import (
    evaluate_strategy_candles,
)
from app.domains.strategy.services.strategy_service import (
    StrategyNotFoundError,
    StrategyValidationError,
    get_strategy,
    get_strategy_version,
)


_SMA_QUANTUM = Decimal("0.0000000000000001")
_SOURCE_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$", re.ASCII)


def _persistable_sma(value: Decimal) -> Decimal:
    """Explicitly round SMA values to the database's 16 decimal places."""
    with localcontext() as context:
        context.prec = 50
        return value.quantize(
            _SMA_QUANTUM,
            rounding=ROUND_HALF_EVEN,
        )


def _validate_source(source: str) -> str:
    if not isinstance(source, str):
        raise StrategyValidationError("Source must be a string")

    if not _SOURCE_PATTERN.fullmatch(source):
        raise StrategyValidationError("Source must be a valid identifier")

    return source


async def evaluate_strategy_version(
    session: AsyncSession,
    *,
    strategy_id: int,
    version: int,
    source: str,
) -> StrategySignalRecord:
    """
    Evaluate an active strategy version against its latest completed
    candles from one explicitly selected source.

    The caller owns the transaction and commit.
    """

    source = _validate_source(source)

    strategy_version = await get_strategy_version(
        session,
        strategy_id=strategy_id,
        version=version,
    )

    # Lock the parent row so status changes serialize with evaluation.
    strategy = await get_strategy_for_update(
        session,
        strategy_id=strategy_id,
    )

    if strategy is None:
        raise StrategyNotFoundError(
            f"Strategy {strategy_id} does not exist"
        )

    if strategy.status != "active":
        raise StrategyValidationError(
            "Only active strategies can be evaluated"
        )

    configuration = strategy_version.configuration
    try:
        needed_candles = required_candles_for_configuration(configuration)
    except StrategyConfigurationError as exc:
        raise StrategyEvaluationError(str(exc)) from exc

    candles = await list_latest_candles(
        session,
        instrument=strategy_version.instrument,
        timeframe=strategy_version.timeframe,
        source=source,
        limit=needed_candles,
    )

    if len(candles) < needed_candles:
        raise StrategyEvaluationError(
            f"Insufficient completed candles: expected at least "
            f"{needed_candles}, received {len(candles)}"
        )

    for previous, current in zip(candles, candles[1:]):
        if previous.timestamp >= current.timestamp:
            raise StrategyEvaluationError(
                "Candle timestamps must be strictly increasing"
            )

    latest_candle = candles[-1]
    now_utc = datetime.now(timezone.utc)

    if configuration.get("type") == STRATEGY_TYPE_MOVING_AVERAGE_CROSSOVER:
        evaluated_ma = evaluate_moving_average_crossover(
            strategy_id=strategy_id,
            strategy_version=version,
            instrument=strategy_version.instrument,
            configuration=configuration,
            prices=[candle.close for candle in candles],
            evaluated_at=now_utc,
        )
        signal, _inserted = await create_signal_if_absent(
            session,
            strategy_version_id=strategy_version.id,
            candle_id=latest_candle.id,
            action=evaluated_ma.action.value,
            fast_sma=_persistable_sma(evaluated_ma.fast_sma),
            slow_sma=_persistable_sma(evaluated_ma.slow_sma),
            previous_fast_sma=_persistable_sma(
                evaluated_ma.previous_fast_sma
            ),
            previous_slow_sma=_persistable_sma(
                evaluated_ma.previous_slow_sma
            ),
            evaluated_at=evaluated_ma.evaluated_at,
            reason=evaluated_ma.reason,
        )
        return signal

    evaluated = evaluate_strategy_candles(
        strategy_id=strategy_id,
        strategy_version=version,
        instrument=strategy_version.instrument,
        configuration=configuration,
        candles=candles,
        evaluated_at=now_utc,
    )

    signal, _inserted = await create_signal_if_absent(
        session,
        strategy_version_id=strategy_version.id,
        candle_id=latest_candle.id,
        action=evaluated.action.value,
        indicators=evaluated.indicators,
        proposed_stop_loss=evaluated.proposed_stop_loss,
        evaluated_at=evaluated.evaluated_at or now_utc,
        reason=evaluated.reason,
    )

    return signal


async def get_strategy_signal_history(
    session: AsyncSession,
    *,
    strategy_id: int,
    limit: int = 50,
    offset: int = 0,
    action: str | None = None,
) -> list[StrategySignalRecord]:
    """
    Return persisted signals for a strategy.

    This operation is read-only. The caller owns the session lifecycle.
    """

    if isinstance(limit, bool) or not isinstance(limit, int):
        raise StrategyValidationError("Limit must be an integer")

    if limit < 1 or limit > 100:
        raise StrategyValidationError("Limit must be between 1 and 100")

    if isinstance(offset, bool) or not isinstance(offset, int):
        raise StrategyValidationError("Offset must be an integer")

    if offset < 0:
        raise StrategyValidationError("Offset must be non-negative")

    if action is not None:
        if not isinstance(action, str):
            raise StrategyValidationError("Invalid signal action")

        action = action.upper()

        if action not in {"BUY", "SELL", "HOLD"}:
            raise StrategyValidationError("Invalid signal action")

    # Raises StrategyNotFoundError when the strategy does not exist.
    await get_strategy(session, strategy_id=strategy_id)

    return await list_strategy_signals(
        session,
        strategy_id=strategy_id,
        limit=limit,
        offset=offset,
        action=action,
    )
