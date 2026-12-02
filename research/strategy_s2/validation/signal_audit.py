"""Conditions C3 & C4: Signal-COUNT-only pre-audit (zero P&L, zero fills, zero prices).

Outputs counts only per strategy x partition (training, validation, pooled train+val):
- total_candles, buy_signals, sell_signals, hold_signals, directional_signals
- upper_bound_trade_estimate (explicitly an upper bound, NOT a real trade count)
- spaced_signal_count (collapses signals closer than declared time_stop_bars within
  each contiguous segment; uses zero price data)
- MDE at 95% CI / 80% power for sigma_R in {1.0, 1.25, 1.5} (stating sigma_R is an assumption)
- sample_status vs the 300-trade gate (per partition and pooled)
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from research.strategy_s2.engine import evaluate_strategy_signals
from research.strategy_s2.types import Candle, DEFAULT_XAUUSD_SPEC, Signal, SymbolSpec
from research.strategy_s2.validation.metrics import minimum_detectable_expectancy_r

MIN_TRADES_GATE = 300
SIGMA_R_ASSUMPTIONS: tuple[Decimal, ...] = (Decimal("1.0"), Decimal("1.25"), Decimal("1.5"))


@dataclass(frozen=True)
class SignalCountAuditRow:
    strategy_id: str
    partition: str  # "training" | "validation" | "pooled_train_val"
    total_candles: int
    buy_signals: int
    sell_signals: int
    hold_signals: int
    directional_signals: int
    upper_bound_trade_estimate: int
    spacing_bars: int
    spaced_signal_count: int
    mde_spaced_sigma_1_0: Decimal
    mde_spaced_sigma_1_25: Decimal
    mde_spaced_sigma_1_5: Decimal
    sigma_assumption_note: str
    sample_status: str  # "OK" | "INSUFFICIENT SAMPLE EXPECTED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_id": self.strategy_id,
            "partition": self.partition,
            "total_candles": self.total_candles,
            "buy_signals": self.buy_signals,
            "sell_signals": self.sell_signals,
            "hold_signals": self.hold_signals,
            "directional_signals": self.directional_signals,
            "upper_bound_trade_estimate": self.upper_bound_trade_estimate,
            "spacing_bars": self.spacing_bars,
            "spaced_signal_count": self.spaced_signal_count,
            "mde_spaced_sigma_1_0": str(self.mde_spaced_sigma_1_0),
            "mde_spaced_sigma_1_25": str(self.mde_spaced_sigma_1_25),
            "mde_spaced_sigma_1_5": str(self.mde_spaced_sigma_1_5),
            "sigma_assumption_note": self.sigma_assumption_note,
            "sample_status": self.sample_status,
        }


def _count_spaced_signals(candles: list[Candle], signals: list[Signal], spacing_bars: int) -> int:
    """Collapse directional signals closer than spacing_bars within each segment (zero price data)."""
    spaced = 0
    last_seg: int | None = None
    bars_since_last = spacing_bars
    for c, s in zip(candles, signals):
        if last_seg is None or c.segment_id != last_seg:
            last_seg = c.segment_id
            bars_since_last = spacing_bars
        else:
            bars_since_last += 1
        if s.side in ("BUY", "SELL") and bars_since_last >= spacing_bars:
            spaced += 1
            bars_since_last = 0
    return spaced


def run_signal_count_audit(
    defn: dict[str, Any],
    candles: list[Candle],
    partition: str,
    *,
    symbol_spec: SymbolSpec = DEFAULT_XAUUSD_SPEC,
) -> SignalCountAuditRow:
    """Count signals ONLY (no P&L, no fills, no timestamps list) and compute MDE for sigma_R in {1.0, 1.25, 1.5}."""
    if partition == "out_of_sample":
        raise PermissionError("Condition C3: signal-count audit reads training and validation ONLY, never OOS.")

    signals = evaluate_strategy_signals(defn, candles, symbol_spec)
    buys = sum(1 for s in signals if s.side == "BUY")
    sells = sum(1 for s in signals if s.side == "SELL")
    holds = sum(1 for s in signals if s.side == "HOLD")
    directional = buys + sells
    spacing_bars = int(defn["exits"].get("time_stop_bars") or 24)
    spaced = _count_spaced_signals(candles, signals, spacing_bars)

    return SignalCountAuditRow(
        strategy_id=defn["strategy_id"],
        partition=partition,
        total_candles=len(candles),
        buy_signals=buys,
        sell_signals=sells,
        hold_signals=holds,
        directional_signals=directional,
        upper_bound_trade_estimate=directional,
        spacing_bars=spacing_bars,
        spaced_signal_count=spaced,
        mde_spaced_sigma_1_0=minimum_detectable_expectancy_r(spaced, Decimal("1.0")),
        mde_spaced_sigma_1_25=minimum_detectable_expectancy_r(spaced, Decimal("1.25")),
        mde_spaced_sigma_1_5=minimum_detectable_expectancy_r(spaced, Decimal("1.5")),
        sigma_assumption_note="sigma_R in {1.0, 1.25, 1.5} is an assumed per-trade R std dev, not observed.",
        sample_status="OK" if spaced >= MIN_TRADES_GATE else "INSUFFICIENT SAMPLE EXPECTED",
    )


def pool_signal_audit_rows(train_row: SignalCountAuditRow, val_row: SignalCountAuditRow) -> SignalCountAuditRow:
    """Pool training + validation count rows without re-running or peeking at OOS."""
    assert train_row.strategy_id == val_row.strategy_id
    buys = train_row.buy_signals + val_row.buy_signals
    sells = train_row.sell_signals + val_row.sell_signals
    holds = train_row.hold_signals + val_row.hold_signals
    directional = buys + sells
    spaced = train_row.spaced_signal_count + val_row.spaced_signal_count
    return SignalCountAuditRow(
        strategy_id=train_row.strategy_id,
        partition="pooled_train_val",
        total_candles=train_row.total_candles + val_row.total_candles,
        buy_signals=buys,
        sell_signals=sells,
        hold_signals=holds,
        directional_signals=directional,
        upper_bound_trade_estimate=directional,
        spacing_bars=train_row.spacing_bars,
        spaced_signal_count=spaced,
        mde_spaced_sigma_1_0=minimum_detectable_expectancy_r(spaced, Decimal("1.0")),
        mde_spaced_sigma_1_25=minimum_detectable_expectancy_r(spaced, Decimal("1.25")),
        mde_spaced_sigma_1_5=minimum_detectable_expectancy_r(spaced, Decimal("1.5")),
        sigma_assumption_note="sigma_R in {1.0, 1.25, 1.5} is an assumed per-trade R std dev, not observed.",
        sample_status="OK" if spaced >= MIN_TRADES_GATE else "INSUFFICIENT SAMPLE EXPECTED",
    )
