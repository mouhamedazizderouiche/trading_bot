"""Conditional cost model derived strictly from MT5 SymbolSpec (Amendment A1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from research.strategy_s2.types import DEFAULT_XAUUSD_SPEC, SymbolSpec


@dataclass(frozen=True, slots=True)
class CostModel:
    """Frozen Protocol v1.1 conditional cost configuration."""

    symbol_spec: SymbolSpec = DEFAULT_XAUUSD_SPEC
    spread_points: int = 25
    slippage_points_per_side: int = 5
    commission_usd_per_lot_rt: Decimal = Decimal("7.00")
    commission_provenance: str = "ESTIMATE_UNVERIFIED"
    double_spread_in_rollover: bool = False
    label: str = "CONDITIONAL"

    def __post_init__(self) -> None:
        if self.spread_points not in (15, 25, 35):
            raise ValueError(f"Spread tier must be 15, 25, or 35 points; got {self.spread_points}")
        if self.slippage_points_per_side < 0:
            raise ValueError("slippage_points_per_side cannot be negative")
        if self.commission_usd_per_lot_rt < 0:
            raise ValueError("commission_usd_per_lot_rt cannot be negative")

    def spread_price(self, timestamp_utc: datetime) -> Decimal:
        dt = timestamp_utc.astimezone(timezone.utc)
        in_rollover = dt.hour >= 22 or dt.hour < 1
        pts = self.spread_points * 2 if (self.double_spread_in_rollover and in_rollover) else self.spread_points
        return self.symbol_spec.points_to_price(pts)

    @property
    def slippage_price_per_side(self) -> Decimal:
        return self.symbol_spec.points_to_price(self.slippage_points_per_side)

    @property
    def commission_price_rt(self) -> Decimal:
        """Convert round-trip commission per 1.00 lot to price distance per oz via contract_size."""
        return self.commission_usd_per_lot_rt / self.symbol_spec.contract_size

    @property
    def commission_price_per_side(self) -> Decimal:
        return self.commission_price_rt / Decimal("2")
