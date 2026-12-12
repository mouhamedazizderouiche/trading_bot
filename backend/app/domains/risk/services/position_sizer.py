import re
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, localcontext
from enum import Enum


_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$", re.ASCII)
_INSTRUMENT_PATTERN = re.compile(r"^[A-Z0-9_]{3,20}$", re.ASCII)


class RiskCalculationError(ValueError):
    """Raised when a proposed trade violates risk calculation rules."""


class TradeSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True, slots=True)
class InstrumentSpecification:
    symbol: str
    base_currency: str
    quote_currency: str
    contract_size: Decimal
    volume_min: Decimal
    volume_max: Decimal
    volume_step: Decimal


@dataclass(frozen=True, slots=True)
class PositionSizeResult:
    symbol: str
    side: TradeSide
    account_currency: str
    quote_currency: str
    equity: Decimal
    risk_fraction: Decimal
    risk_budget: Decimal
    entry_price: Decimal
    stop_loss: Decimal
    price_distance: Decimal
    contract_size: Decimal
    quote_to_account_rate: Decimal
    price_risk_per_lot: Decimal
    estimated_entry_cost_per_lot: Decimal
    total_risk_per_lot: Decimal
    raw_volume: Decimal
    volume: Decimal
    estimated_total_risk: Decimal


def _require_decimal(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be a Decimal")

    if not value.is_finite():
        raise RiskCalculationError(f"{name} must be finite")


def _require_positive(name: str, value: Decimal) -> None:
    _require_decimal(name, value)

    if value <= Decimal("0"):
        raise RiskCalculationError(f"{name} must be greater than zero")


def _validate_currency(name: str, currency: str) -> None:
    if (
        not isinstance(currency, str)
        or not _CURRENCY_PATTERN.fullmatch(currency)
    ):
        raise RiskCalculationError(
            f"{name} must be a three-letter uppercase currency code"
        )


def _floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    steps = (value / step).to_integral_value(rounding=ROUND_DOWN)
    return steps * step


def calculate_position_size(
    *,
    specification: InstrumentSpecification,
    side: TradeSide,
    account_currency: str,
    equity: Decimal,
    risk_fraction: Decimal,
    entry_price: Decimal,
    stop_loss: Decimal,
    quote_to_account_rate: Decimal,
    estimated_entry_cost_per_lot: Decimal,
) -> PositionSizeResult:
    """
    Calculate stop-loss-based position size.

    quote_to_account_rate converts one unit of quote currency
    into one unit of account currency.

    When quote and account currencies are identical, the rate
    must be exactly 1.

    estimated_entry_cost_per_lot represents entry-side estimated costs
    in account currency: commission plus a separate slippage allowance,
    explicitly excluding spread (spread is already embedded in executable
    ask/bid fill prices; adding spread here would double-count).

    Volume is rounded down. The minimum volume is never
    allowed to increase the configured risk budget.
    """

    if not isinstance(specification, InstrumentSpecification):
        raise RiskCalculationError("Invalid instrument specification")

    if not isinstance(side, TradeSide):
        raise RiskCalculationError("side must be BUY or SELL")

    if (
        not isinstance(specification.symbol, str)
        or not _INSTRUMENT_PATTERN.fullmatch(specification.symbol)
    ):
        raise RiskCalculationError("Instrument symbol is invalid")

    _validate_currency("base_currency", specification.base_currency)
    _validate_currency("quote_currency", specification.quote_currency)
    _validate_currency("account_currency", account_currency)

    _require_positive("contract_size", specification.contract_size)
    _require_positive("volume_min", specification.volume_min)
    _require_positive("volume_max", specification.volume_max)
    _require_positive("volume_step", specification.volume_step)

    _require_positive("equity", equity)
    _require_positive("risk_fraction", risk_fraction)
    _require_positive("entry_price", entry_price)
    _require_positive("stop_loss", stop_loss)
    _require_positive("quote_to_account_rate", quote_to_account_rate)
    _require_decimal("estimated_entry_cost_per_lot", estimated_entry_cost_per_lot)

    if specification.quote_currency == account_currency:
        if quote_to_account_rate != Decimal("1"):
            raise RiskCalculationError(
                "Conversion rate must equal 1 when quote and account currencies match"
            )

    if risk_fraction > Decimal("1"):
        raise RiskCalculationError(
            "risk_fraction cannot exceed 1 (100%)"
        )

    if estimated_entry_cost_per_lot < Decimal("0"):
        raise RiskCalculationError(
            "estimated_entry_cost_per_lot cannot be negative"
        )

    if specification.volume_min > specification.volume_max:
        raise RiskCalculationError(
            "Minimum volume cannot exceed maximum volume"
        )

    if specification.volume_min % specification.volume_step != 0:
        raise RiskCalculationError(
            "Minimum volume must align with the volume step"
        )

    if side == TradeSide.BUY and stop_loss >= entry_price:
        raise RiskCalculationError(
            "BUY stop-loss must be below entry price"
        )

    if side == TradeSide.SELL and stop_loss <= entry_price:
        raise RiskCalculationError(
            "SELL stop-loss must be above entry price"
        )

    with localcontext() as context:
        context.prec = 50

        price_distance = abs(entry_price - stop_loss)
        risk_budget = equity * risk_fraction

        quote_currency_risk = (
            price_distance * specification.contract_size
        )

        price_risk_per_lot = (
            quote_currency_risk * quote_to_account_rate
        )

        total_risk_per_lot = (
            price_risk_per_lot + estimated_entry_cost_per_lot
        )

        if total_risk_per_lot <= Decimal("0"):
            raise RiskCalculationError(
                "Total risk per lot must be greater than zero"
            )

        raw_volume = risk_budget / total_risk_per_lot

        maximum_aligned_volume = _floor_to_step(
            specification.volume_max,
            specification.volume_step,
        )

        volume = min(
            _floor_to_step(raw_volume, specification.volume_step),
            maximum_aligned_volume,
        )

        if volume < specification.volume_min:
            raise RiskCalculationError(
                "Calculated position is below the instrument minimum volume"
            )

        estimated_total_risk = volume * total_risk_per_lot

        if estimated_total_risk > risk_budget:
            raise RiskCalculationError(
                "Calculated position exceeds the permitted risk budget"
            )

        return PositionSizeResult(
            symbol=specification.symbol,
            side=side,
            account_currency=account_currency,
            quote_currency=specification.quote_currency,
            equity=equity,
            risk_fraction=risk_fraction,
            risk_budget=risk_budget,
            entry_price=entry_price,
            stop_loss=stop_loss,
            price_distance=price_distance,
            contract_size=specification.contract_size,
            quote_to_account_rate=quote_to_account_rate,
            price_risk_per_lot=price_risk_per_lot,
            estimated_entry_cost_per_lot=estimated_entry_cost_per_lot,
            total_risk_per_lot=total_risk_per_lot,
            raw_volume=raw_volume,
            volume=volume,
            estimated_total_risk=estimated_total_risk,
        )
