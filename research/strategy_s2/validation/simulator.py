"""Causal backtest simulator implementing Amendments A2 & A3 verbatim.

- Entry at candle t+1 open +/- spread/slippage (never look-ahead).
- A2: If SL and TP (or +1R partial) are both reachable in one M5 candle, STOP hits first.
- A2: Stops gapped through fill at worse of open or stop, plus slippage.
- A3: Only calendar-known closes exit ahead of market close. Unplanned data holes
  never exit with foresight; open trades across an unplanned hole are marked
  GAP_INTERRUPTED and valued at worse of stop or first post-gap open (+ exit cost).
- Monotonic trailing stop evaluated on closed candles only (may tighten, never widen).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from research.strategy_s2.data_loader import M5_STEP_SEC, is_calendar_known_close
from research.strategy_s2.engine import parse_utc_windows
from research.strategy_s2.indicators import compute_indicator_map
from research.strategy_s2.types import Candle, ExitReason, Signal, TradeRecord
from research.strategy_s2.validation.costs import CostModel

ZERO = Decimal("0")
ONE = Decimal("1")
SCRATCH_THRESHOLD_R = Decimal("0.10")


@dataclass
class _OpenPos:
    side: str
    signal_epoch_sec: int
    entry_epoch_sec: int
    entry_fill: Decimal
    original_stop: Decimal
    current_stop: Decimal
    initial_risk: Decimal
    take_profit: Decimal | None
    remaining_weight: Decimal
    realized_gross_r: Decimal
    partial_taken: bool
    bars_held: int
    segment_id: int


def simulate_trades(
    defn: dict[str, Any],
    candles: list[Candle],
    signals: list[Signal],
    cost_model: CostModel,
) -> list[TradeRecord]:
    """Simulate trades strictly chronologically with zero look-ahead."""
    if len(candles) != len(signals):
        raise ValueError("candles and signals must have identical length and alignment")

    exits_cfg = defn["exits"]
    partial_cfg = exits_cfg["partial_close_at_1r"]
    trail_cfg = exits_cfg["trailing_stop"]
    tp_r = Decimal(str(exits_cfg["take_profit_r"])) if exits_cfg.get("take_profit_r") is not None else None
    time_stop_bars = exits_cfg.get("time_stop_bars")
    time_stop_min_r = Decimal(str(exits_cfg.get("time_stop_min_r", 0.25)))
    exit_on_opp = bool(exits_cfg.get("exit_on_opposite_signal", True))
    allowed_windows = parse_utc_windows(defn["session_filter"]["allowed_utc_windows"])

    # Precompute ATR per segment for trailing stop only (if enabled)
    atr_by_epoch: dict[int, Decimal | None] = {}
    if trail_cfg.get("enabled"):
        seg_start = 0
        for idx in range(len(candles)):
            is_end = idx == len(candles) - 1 or candles[idx + 1].epoch_sec - candles[idx].epoch_sec != M5_STEP_SEC
            if is_end:
                seg = candles[seg_start : idx + 1]
                imap = compute_indicator_map(seg, defn["indicators"], cost_model.symbol_spec.point_size)
                atr_vals = imap[trail_cfg["atr_alias"]]["value"]
                for c, av in zip(seg, atr_vals):
                    atr_by_epoch[c.epoch_sec] = av
                seg_start = idx + 1

    trades: list[TradeRecord] = []
    pos: _OpenPos | None = None
    pending_signal: Signal | None = None
    trade_id = 0

    def _close_pos(
        p: _OpenPos,
        exit_epoch: int,
        raw_exit_price: Decimal,
        exit_ts,
        reason: ExitReason,
    ) -> None:
        nonlocal trade_id
        trade_id += 1
        slip = cost_model.slippage_price_per_side
        if p.side == "BUY":
            exit_fill = raw_exit_price - slip
            rem_gross_r = (exit_fill - p.entry_fill) / p.initial_risk
        else:
            exit_fill = raw_exit_price + cost_model.spread_price(exit_ts) + slip
            rem_gross_r = (p.entry_fill - exit_fill) / p.initial_risk

        total_gross_r = p.realized_gross_r + p.remaining_weight * rem_gross_r
        # Spread & slippage are already embedded in entry_fill and exit_fill; commission is applied once RT.
        comm_r = cost_model.commission_price_rt / p.initial_risk
        net_r = total_gross_r - comm_r
        trades.append(
            TradeRecord(
                trade_id=trade_id,
                strategy_id=defn["strategy_id"],
                side=p.side,  # type: ignore[arg-type]
                signal_epoch_sec=p.signal_epoch_sec,
                entry_epoch_sec=p.entry_epoch_sec,
                exit_epoch_sec=exit_epoch,
                entry_fill_price=p.entry_fill,
                original_stop_loss=p.original_stop,
                final_stop_loss=p.current_stop,
                exit_fill_price=exit_fill,
                initial_risk_price=p.initial_risk,
                partial_taken=p.partial_taken,
                gross_r=total_gross_r,
                cost_r=comm_r,
                net_r=net_r,
                exit_reason=reason,
                bars_held=p.bars_held,
                segment_id=p.segment_id,
                cost_tier_points=cost_model.spread_points,
                is_scratch=abs(net_r) <= SCRATCH_THRESHOLD_R,
            )
        )

    for i, candle in enumerate(candles):
        # 1. Detect if an unplanned data hole occurred between candle[i-1] and candle[i] (Amendment A3)
        if i > 0 and candle.epoch_sec - candles[i - 1].epoch_sec != M5_STEP_SEC:
            # Pending signal from before a gap cannot fill across a gap
            pending_signal = None
            if pos is not None:
                # Amendment A3: Conservative valuation at worse of active stop OR first post-gap open
                if pos.side == "BUY":
                    conservative_exit = min(pos.current_stop, candle.open)
                else:
                    conservative_exit = max(pos.current_stop, candle.open)
                _close_pos(pos, candle.epoch_sec, conservative_exit, candle.timestamp_utc, "GAP_INTERRUPTED")
                pos = None

        # 2. Fill pending signal from previous bar at THIS bar's open (next_candle_open)
        if pending_signal is not None and pos is None:
            sig = pending_signal
            pending_signal = None
            assert sig.proposed_stop_loss is not None
            slip = cost_model.slippage_price_per_side
            if sig.side == "BUY":
                entry_fill = candle.open + cost_model.spread_price(candle.timestamp_utc) + slip
                init_risk = entry_fill - sig.proposed_stop_loss
                tp_price = (entry_fill + tp_r * init_risk) if tp_r is not None else None
            else:
                entry_fill = candle.open - slip
                init_risk = sig.proposed_stop_loss - entry_fill
                tp_price = (entry_fill - tp_r * init_risk) if tp_r is not None else None

            if init_risk > ZERO:
                pos = _OpenPos(
                    side=sig.side,
                    signal_epoch_sec=sig.candle_epoch_sec,
                    entry_epoch_sec=candle.epoch_sec,
                    entry_fill=entry_fill,
                    original_stop=sig.proposed_stop_loss,
                    current_stop=sig.proposed_stop_loss,
                    initial_risk=init_risk,
                    take_profit=tp_price,
                    remaining_weight=ONE,
                    realized_gross_r=ZERO,
                    partial_taken=False,
                    bars_held=0,
                    segment_id=candle.segment_id,
                )

        # 3. Evaluate open position on this completed candle (Amendment A2: STOP ALWAYS FIRST)
        if pos is not None:
            pos.bars_held += 1
            spread_now = cost_model.spread_price(candle.timestamp_utc)

            if pos.side == "BUY":
                # Gap-through-stop check at open
                if candle.open <= pos.current_stop:
                    _close_pos(pos, candle.epoch_sec, min(candle.open, pos.current_stop), candle.timestamp_utc, "STOP_LOSS")
                    pos = None
                # Intra-candle stop check BEFORE partial/TP (Amendment A2)
                elif candle.low <= pos.current_stop:
                    reason: ExitReason = "TRAILING_STOP" if pos.current_stop > pos.original_stop else "STOP_LOSS"
                    _close_pos(pos, candle.epoch_sec, pos.current_stop, candle.timestamp_utc, reason)
                    pos = None
                else:
                    # +1R partial close check
                    one_r_level = pos.entry_fill + pos.initial_risk
                    if partial_cfg.get("enabled") and not pos.partial_taken and candle.high >= one_r_level:
                        frac = Decimal(str(partial_cfg.get("close_fraction", 0.5)))
                        p_fill = one_r_level - cost_model.slippage_price_per_side
                        pos.realized_gross_r += frac * ((p_fill - pos.entry_fill) / pos.initial_risk)
                        pos.remaining_weight -= frac
                        pos.partial_taken = True
                        if partial_cfg.get("move_stop_to_breakeven_plus_cost", True):
                            be = pos.entry_fill + cost_model.commission_price_rt + cost_model.slippage_price_per_side
                            pos.current_stop = max(pos.current_stop, be)  # Monotonic: never widen

                    # Take-profit check
                    if pos.take_profit is not None and candle.high >= pos.take_profit:
                        _close_pos(pos, candle.epoch_sec, pos.take_profit, candle.timestamp_utc, "TAKE_PROFIT")
                        pos = None
            else:
                # SHORT: Ask prices are Bid + spread_now
                ask_open = candle.open + spread_now
                ask_high = candle.high + spread_now
                ask_low = candle.low + spread_now

                if ask_open >= pos.current_stop:
                    # Gap-through-stop: worse of open or stop
                    worse_bid = max(candle.open, pos.current_stop - spread_now)
                    _close_pos(pos, candle.epoch_sec, worse_bid, candle.timestamp_utc, "STOP_LOSS")
                    pos = None
                elif ask_high >= pos.current_stop:
                    reason = "TRAILING_STOP" if pos.current_stop < pos.original_stop else "STOP_LOSS"
                    _close_pos(pos, candle.epoch_sec, pos.current_stop - spread_now, candle.timestamp_utc, reason)
                    pos = None
                else:
                    one_r_level = pos.entry_fill - pos.initial_risk
                    if partial_cfg.get("enabled") and not pos.partial_taken and ask_low <= one_r_level:
                        frac = Decimal(str(partial_cfg.get("close_fraction", 0.5)))
                        p_fill = one_r_level + cost_model.slippage_price_per_side
                        pos.realized_gross_r += frac * ((pos.entry_fill - p_fill) / pos.initial_risk)
                        pos.remaining_weight -= frac
                        pos.partial_taken = True
                        if partial_cfg.get("move_stop_to_breakeven_plus_cost", True):
                            be = pos.entry_fill - cost_model.commission_price_rt - cost_model.slippage_price_per_side
                            pos.current_stop = min(pos.current_stop, be)  # Monotonic: never widen

                    if pos.take_profit is not None and ask_low <= pos.take_profit:
                        _close_pos(pos, candle.epoch_sec, pos.take_profit - spread_now, candle.timestamp_utc, "TAKE_PROFIT")
                        pos = None

        # 4. Closed-candle exits & monotonic trailing stop update
        if pos is not None:
            # Calendar-known boundary exit (Amendment A3: no unplanned-gap foresight)
            if is_calendar_known_close(candle.epoch_sec, allowed_windows):
                _close_pos(pos, candle.epoch_sec, candle.close, candle.timestamp_utc, "CALENDAR_CLOSE")
                pos = None
            elif time_stop_bars is not None and pos.bars_held >= int(time_stop_bars):
                unrealized_r = (
                    (candle.close - pos.entry_fill) / pos.initial_risk
                    if pos.side == "BUY"
                    else (pos.entry_fill - candle.close) / pos.initial_risk
                )
                if unrealized_r < time_stop_min_r:
                    _close_pos(pos, candle.epoch_sec, candle.close, candle.timestamp_utc, "TIME_STOP")
                    pos = None

        if pos is not None:
            sig = signals[i]
            if exit_on_opp and ((pos.side == "BUY" and sig.side == "SELL") or (pos.side == "SELL" and sig.side == "BUY")):
                # Close on opposite signal; never reverse in a single step
                _close_pos(pos, candle.epoch_sec, candle.close, candle.timestamp_utc, "OPPOSITE_SIGNAL")
                pos = None
            elif trail_cfg.get("enabled"):
                act_r = Decimal(str(trail_cfg["activate_after_r"]))
                atr_v = atr_by_epoch.get(candle.epoch_sec)
                if atr_v is not None and atr_v > ZERO:
                    mult = Decimal(str(trail_cfg["atr_multiplier"]))
                    if pos.side == "BUY" and (candle.close - pos.entry_fill) >= act_r * pos.initial_risk:
                        candidate = candle.close - mult * atr_v
                        pos.current_stop = max(pos.current_stop, candidate)  # Strictly monotonic
                    elif pos.side == "SELL" and (pos.entry_fill - candle.close) >= act_r * pos.initial_risk:
                        candidate = candle.close + mult * atr_v
                        pos.current_stop = min(pos.current_stop, candidate)  # Strictly monotonic

        # 5. Queue new signal for next candle open if flat and not at calendar close
        if pos is None and signals[i].side in ("BUY", "SELL"):
            if not is_calendar_known_close(candle.epoch_sec, allowed_windows):
                pending_signal = signals[i]

    return trades
