import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from enum import Enum
from typing import Any


_INSTRUMENT_PATTERN = re.compile(r"^[A-Z0-9_]{3,20}$")
_ALLOWED_CONFIGURATION_KEYS = {
    "type",
    "fast_period",
    "slow_period",
}
_STRATEGY_TYPE = "moving_average_crossover"
_MAX_PERIOD = 10_000
_MAX_OBSERVATIONS = _MAX_PERIOD + 1


class StrategyEvaluationError(ValueError):
    """Raised when strategy evaluation inputs are invalid."""


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass(frozen=True, slots=True)
class StrategySignal:
    strategy_id: int
    strategy_version: int
    instrument: str
    action: SignalAction
    fast_sma: Decimal
    slow_sma: Decimal
    previous_fast_sma: Decimal
    previous_slow_sma: Decimal
    evaluated_at: datetime
    reason: str


def _validate_identity(
    strategy_id: int,
    strategy_version: int,
    instrument: str,
) -> None:
    if type(strategy_id) is not int or strategy_id <= 0:
        raise StrategyEvaluationError(
            "strategy_id must be a positive integer"
        )

    if type(strategy_version) is not int or strategy_version <= 0:
        raise StrategyEvaluationError(
            "strategy_version must be a positive integer"
        )

    if (
        not isinstance(instrument, str)
        or not _INSTRUMENT_PATTERN.fullmatch(instrument)
    ):
        raise StrategyEvaluationError("Instrument format is invalid")


def _validate_configuration(
    configuration: dict[str, Any],
) -> tuple[int, int]:
    if not isinstance(configuration, dict):
        raise StrategyEvaluationError(
            "Configuration must be a JSON object"
        )

    if set(configuration) != _ALLOWED_CONFIGURATION_KEYS:
        raise StrategyEvaluationError(
            "Configuration must contain exactly type, fast_period, "
            "and slow_period"
        )

    if configuration["type"] != _STRATEGY_TYPE:
        raise StrategyEvaluationError("Unsupported strategy type")

    fast_period = configuration["fast_period"]
    slow_period = configuration["slow_period"]

    if type(fast_period) is not int or type(slow_period) is not int:
        raise StrategyEvaluationError(
            "Moving average periods must be integers"
        )

    if not 1 <= fast_period <= _MAX_PERIOD:
        raise StrategyEvaluationError(
            "fast_period must be between 1 and 10000"
        )

    if not 1 <= slow_period <= _MAX_PERIOD:
        raise StrategyEvaluationError(
            "slow_period must be between 1 and 10000"
        )

    if fast_period >= slow_period:
        raise StrategyEvaluationError(
            "slow_period must be greater than fast_period"
        )

    return fast_period, slow_period


def _validate_prices(prices: Sequence[Decimal]) -> None:
    if (
        not isinstance(prices, Sequence)
        or isinstance(prices, (str, bytes, bytearray))
    ):
        raise StrategyEvaluationError(
            "Prices must be a sequence of Decimal values"
        )

    if len(prices) > _MAX_OBSERVATIONS:
        raise StrategyEvaluationError(
            "Price history exceeds the maximum observation limit"
        )

    for price in prices:
        if not isinstance(price, Decimal):
            raise StrategyEvaluationError(
                "Every price must be a Decimal"
            )

        if not price.is_finite() or price <= 0:
            raise StrategyEvaluationError(
                "Every price must be finite and positive"
            )

        if max(0, -price.as_tuple().exponent) > 8:
            raise StrategyEvaluationError(
                "Every price supports at most 8 decimal places"
            )

        integer_digits = max(
            0,
            len(price.as_tuple().digits) + price.as_tuple().exponent,
        )

        if integer_digits > 12:
            raise StrategyEvaluationError(
                "Every price exceeds NUMERIC(20,8) integer capacity"
            )


def _simple_moving_average(
    prices: Sequence[Decimal],
    period: int,
) -> Decimal:
    with localcontext() as context:
        context.prec = 50
        return sum(prices, Decimal("0")) / Decimal(period)


def evaluate_moving_average_crossover(
    *,
    strategy_id: int,
    strategy_version: int,
    instrument: str,
    configuration: dict[str, Any],
    prices: Sequence[Decimal],
    evaluated_at: datetime,
) -> StrategySignal:
    """
    Evaluate a moving-average crossover using completed price observations.

    The latest observation determines the current averages. The preceding
    observation determines the previous averages.

    This function only produces a signal. It never creates or submits orders.
    """
    _validate_identity(
        strategy_id,
        strategy_version,
        instrument,
    )

    fast_period, slow_period = _validate_configuration(configuration)
    _validate_prices(prices)

    if len(prices) < slow_period + 1:
        raise StrategyEvaluationError(
            "Insufficient price history: at least slow_period + 1 "
            "observations are required"
        )

    if (
        not isinstance(evaluated_at, datetime)
        or evaluated_at.tzinfo is None
        or evaluated_at.utcoffset() is None
    ):
        raise StrategyEvaluationError(
            "Evaluation timestamp must be timezone-aware"
        )

    timestamp = evaluated_at.astimezone(timezone.utc)

    previous_prices = prices[:-1]

    with localcontext() as context:
        context.prec = 50

        fast_sma = _simple_moving_average(
            prices[-fast_period:],
            fast_period,
        )
        slow_sma = _simple_moving_average(
            prices[-slow_period:],
            slow_period,
        )
        previous_fast_sma = _simple_moving_average(
            previous_prices[-fast_period:],
            fast_period,
        )
        previous_slow_sma = _simple_moving_average(
            previous_prices[-slow_period:],
            slow_period,
        )

    if (
        previous_fast_sma <= previous_slow_sma
        and fast_sma > slow_sma
    ):
        action = SignalAction.BUY
        reason = "Bullish moving average crossover"

    elif (
        previous_fast_sma >= previous_slow_sma
        and fast_sma < slow_sma
    ):
        action = SignalAction.SELL
        reason = "Bearish moving average crossover"

    else:
        action = SignalAction.HOLD
        reason = "No moving average crossover"

    return StrategySignal(
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        instrument=instrument,
        action=action,
        fast_sma=fast_sma,
        slow_sma=slow_sma,
        previous_fast_sma=previous_fast_sma,
        previous_slow_sma=previous_slow_sma,
        evaluated_at=timestamp,
        reason=reason,
    )
