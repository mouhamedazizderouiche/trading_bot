"""Null controls (Amendment E2): matched side/hour/holding-time random control, direction placebo, same-side drift."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import random
from typing import Sequence

from research.strategy_s2.types import Candle, Signal, TradeRecord
from research.strategy_s2.validation.costs import CostModel


def make_direction_placebo_signals(
    candles: list[Candle],
    original_signals: list[Signal],
) -> list[Signal]:
    """Flip BUY <-> SELL at the exact same entry timestamps with symmetric stop distance."""
    flipped: list[Signal] = []
    for c, s in zip(candles, original_signals):
        if s.side == "HOLD" or s.proposed_stop_loss is None:
            flipped.append(s)
            continue
        dist = abs(c.close - s.proposed_stop_loss)
        if s.side == "BUY":
            flipped.append(
                Signal(
                    strategy_id=f"{s.strategy_id}__placebo_flip",
                    candle_epoch_sec=s.candle_epoch_sec,
                    timestamp_utc=s.timestamp_utc,
                    side="SELL",
                    proposed_stop_loss=c.close + dist,
                    rationale="direction_placebo_flip",
                )
            )
        else:
            flipped.append(
                Signal(
                    strategy_id=f"{s.strategy_id}__placebo_flip",
                    candle_epoch_sec=s.candle_epoch_sec,
                    timestamp_utc=s.timestamp_utc,
                    side="BUY",
                    proposed_stop_loss=max(Decimal("0.01"), c.close - dist),
                    rationale="direction_placebo_flip",
                )
            )
    return flipped


@dataclass(frozen=True)
class MatchedControlSummary:
    draws: int
    random_mean_net_r: Decimal
    random_p95_net_r: Decimal
    same_side_drift_gross_r: Decimal
    same_side_drift_net_r: Decimal


def evaluate_matched_random_and_drift_controls(
    candles: list[Candle],
    strategy_trades: Sequence[TradeRecord],
    cost_model: CostModel,
    *,
    draws: int = 100,
    seed: int = 20261128,
) -> MatchedControlSummary:
    """Amendment E2: Match strategy's exact side mix, UTC hour-of-day, and holding-time (bars_held) distribution.

    For each trade in strategy_trades, sample a random entry bar from the same UTC hour
    within a contiguous segment that has at least `bars_held` bars ahead, enter with the
    same side, hold for `bars_held` bars, and value in R using that trade's initial risk
    with the exact CostModel (spread + slippage + commission).
    """
    if not strategy_trades or not candles:
        z = Decimal("0.0000")
        return MatchedControlSummary(draws=draws, random_mean_net_r=z, random_p95_net_r=z, same_side_drift_gross_r=z, same_side_drift_net_r=z)

    # Index eligible start bars by UTC hour, storing contiguous remaining bars in same segment
    n = len(candles)
    rem_in_seg = [0] * n
    for i in range(n - 2, -1, -1):
        if candles[i + 1].segment_id == candles[i].segment_id:
            rem_in_seg[i] = rem_in_seg[i + 1] + 1

    by_hour: dict[int, list[int]] = defaultdict(list)
    for i, c in enumerate(candles):
        by_hour[c.timestamp_utc.hour].append(i)

    trade_specs = []
    for t in strategy_trades:
        hr = datetime.fromtimestamp(t.entry_epoch_sec, tz=timezone.utc).hour
        trade_specs.append((t.side, hr, max(1, t.bars_held), float(t.initial_risk_price)))

    slip = float(cost_model.slippage_price_per_side)
    comm_rt = float(cost_model.commission_price_rt)

    rng = random.Random(seed)
    draw_net_means: list[float] = []
    draw_gross_means: list[float] = []

    for _ in range(draws):
        sum_net = 0.0
        sum_gross = 0.0
        used = 0
        for side, hr, hold, risk in trade_specs:
            pool = by_hour.get(hr)
            if not pool:
                continue
            # Pick a random index in the same UTC hour with sufficient contiguous bars
            chosen = -1
            for _attempt in range(8):
                cand = pool[rng.randrange(len(pool))]
                if rem_in_seg[cand] >= hold:
                    chosen = cand
                    break
            if chosen < 0:
                continue
            entry_c = candles[chosen]
            exit_c = candles[chosen + hold]
            sp_entry = float(cost_model.spread_price(entry_c.timestamp_utc))
            sp_exit = float(cost_model.spread_price(exit_c.timestamp_utc))

            if side == "BUY":
                gross_price = float(exit_c.close) - float(entry_c.open)
                net_price = (float(exit_c.close) - slip) - (float(entry_c.open) + sp_entry + slip) - comm_rt
            else:
                gross_price = float(entry_c.open) - float(exit_c.close)
                net_price = (float(entry_c.open) - slip) - (float(exit_c.close) + sp_exit + slip) - comm_rt

            sum_gross += gross_price / risk
            sum_net += net_price / risk
            used += 1

        if used > 0:
            draw_gross_means.append(sum_gross / used)
            draw_net_means.append(sum_net / used)

    if not draw_net_means:
        z = Decimal("0.0000")
        return MatchedControlSummary(draws=draws, random_mean_net_r=z, random_p95_net_r=z, same_side_drift_gross_r=z, same_side_drift_net_r=z)

    sorted_net = sorted(draw_net_means)
    mean_net = sum(sorted_net) / len(sorted_net)
    p95_net = sorted_net[min(len(sorted_net) - 1, int(0.95 * len(sorted_net)))]
    mean_gross = sum(draw_gross_means) / len(draw_gross_means)

    return MatchedControlSummary(
        draws=len(sorted_net),
        random_mean_net_r=Decimal(f"{mean_net:.4f}"),
        random_p95_net_r=Decimal(f"{p95_net:.4f}"),
        same_side_drift_gross_r=Decimal(f"{mean_gross:.4f}"),
        same_side_drift_net_r=Decimal(f"{mean_net:.4f}"),
    )
