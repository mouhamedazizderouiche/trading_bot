from dataclasses import dataclass
from decimal import Decimal, localcontext


_MAX_ABS_VALUE = Decimal("1000000000000")
_MAX_DECIMAL_SCALE = 8


def _exceeds_supported_scale(value: Decimal) -> bool:
    """Return whether a value requires rounding to fit Numeric(20, 8)."""
    if value.is_zero():
        return False

    sign, digits, exponent = value.as_tuple()

    if exponent >= -_MAX_DECIMAL_SCALE:
        return False

    required_trailing_zeros = -_MAX_DECIMAL_SCALE - exponent
    actual_trailing_zeros = 0

    for digit in reversed(digits):
        if digit != 0:
            break
        actual_trailing_zeros += 1

    return actual_trailing_zeros < required_trailing_zeros


class PositionCalculationError(ValueError):
    """Raised when position calculation inputs are invalid."""


@dataclass(frozen=True)
class RemainingRisk:
    """Risk and cost breakdown for the unclosed part of a position."""

    price_risk: Decimal
    locked_profit: Decimal
    estimated_exit_cost_reserve: Decimal
    total_risk: Decimal


def _validate_side(side: str) -> None:
    if not isinstance(side, str):
        raise TypeError("side must be a string")

    if side not in ("buy", "sell"):
        raise PositionCalculationError("side must be 'buy' or 'sell'")


def _validate_decimal(
    name: str,
    value: Decimal,
    *,
    positive: bool = False,
    non_negative: bool = False,
) -> None:
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be a Decimal")

    if not value.is_finite():
        raise PositionCalculationError(f"{name} must be finite")

    if _exceeds_supported_scale(value):
        raise PositionCalculationError(
            f"{name} cannot be represented exactly at 8 decimal places"
        )

    if abs(value) >= _MAX_ABS_VALUE:
        raise PositionCalculationError(f"{name} exceeds supported numeric range")

    if positive and value <= 0:
        raise PositionCalculationError(f"{name} must be greater than zero")

    if non_negative and value < 0:
        raise PositionCalculationError(f"{name} cannot be negative")


def _validate_result(name: str, value: Decimal) -> Decimal:
    if not value.is_finite() or abs(value) >= _MAX_ABS_VALUE:
        raise PositionCalculationError(
            f"{name} exceeds supported numeric range"
        )

    if _exceeds_supported_scale(value):
        raise PositionCalculationError(
            f"{name} cannot be represented exactly at 8 decimal places"
        )

    return value


def calculate_realized_pnl(
    *,
    side: str,
    entry_price: Decimal,
    execution_price: Decimal,
    volume: Decimal,
    contract_size: Decimal,
    quote_to_account_rate: Decimal,
) -> Decimal:
    """Calculate gross realized P&L in the account currency."""

    _validate_side(side)
    _validate_decimal("entry_price", entry_price, positive=True)
    _validate_decimal("execution_price", execution_price, positive=True)
    _validate_decimal("volume", volume, positive=True)
    _validate_decimal("contract_size", contract_size, positive=True)
    _validate_decimal(
        "quote_to_account_rate",
        quote_to_account_rate,
        positive=True,
    )

    with localcontext() as context:
        context.prec = 50

        if side == "buy":
            price_difference = execution_price - entry_price
        else:
            price_difference = entry_price - execution_price

        result = (
            price_difference
            * volume
            * contract_size
            * quote_to_account_rate
        )

    return _validate_result("realized_pnl", result)


def calculate_remaining_risk(
    *,
    side: str,
    entry_price: Decimal,
    current_stop_loss: Decimal,
    remaining_volume: Decimal,
    contract_size: Decimal,
    quote_to_account_rate: Decimal,
    estimated_exit_cost_per_lot: Decimal,
) -> RemainingRisk:
    """
    Calculate remaining price risk and estimated exit-cost reserve.

    Price risk is measured from entry to the current stop and is clamped
    at zero when the stop reaches or crosses entry.

    Locked profit is reported separately and is not treated as guaranteed.

    estimated_exit_cost_per_lot must represent exit-side costs only,
    denominated in account currency. It must not include entry costs
    already incurred or spread already reflected in executable
    bid/ask prices.
    """

    _validate_side(side)
    _validate_decimal("entry_price", entry_price, positive=True)
    _validate_decimal("current_stop_loss", current_stop_loss, positive=True)
    _validate_decimal(
        "remaining_volume",
        remaining_volume,
        non_negative=True,
    )
    _validate_decimal("contract_size", contract_size, positive=True)
    _validate_decimal(
        "quote_to_account_rate",
        quote_to_account_rate,
        positive=True,
    )
    _validate_decimal(
        "estimated_exit_cost_per_lot",
        estimated_exit_cost_per_lot,
        non_negative=True,
    )

    with localcontext() as context:
        context.prec = 50

        if side == "buy":
            adverse_distance = max(
                Decimal("0"),
                entry_price - current_stop_loss,
            )
            favorable_distance = max(
                Decimal("0"),
                current_stop_loss - entry_price,
            )
        else:
            adverse_distance = max(
                Decimal("0"),
                current_stop_loss - entry_price,
            )
            favorable_distance = max(
                Decimal("0"),
                entry_price - current_stop_loss,
            )

        multiplier = (
            remaining_volume
            * contract_size
            * quote_to_account_rate
        )

        price_risk = adverse_distance * multiplier
        locked_profit = favorable_distance * multiplier
        exit_cost_reserve = (
            remaining_volume * estimated_exit_cost_per_lot
        )
        total_risk = price_risk + exit_cost_reserve

    return RemainingRisk(
        price_risk=_validate_result("price_risk", price_risk),
        locked_profit=_validate_result("locked_profit", locked_profit),
        estimated_exit_cost_reserve=_validate_result(
            "estimated_exit_cost_reserve",
            exit_cost_reserve,
        ),
        total_risk=_validate_result("total_risk", total_risk),
    )
