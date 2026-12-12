from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.domains.strategy.services.configuration import (
    describe_strategy_rules,
    required_candles_for_configuration,
    validate_strategy_configuration,
)
from app.domains.strategy.services.signal_evaluator import SignalAction, StrategyEvaluationError
from app.domains.strategy.services.xau_strategies import (
    CandleLike,
    compute_atr,
    evaluate_strategy_candles,
)


@dataclass(frozen=True, slots=True)
class BacktestOptions:
    initial_equity: float = 10_000.0
    risk_per_trade_pct: float = 1.0
    spread_dollars: float = 0.25
    commission_per_oz: float = 0.05
    slippage_dollars: float = 0.05
    default_atr_stop_mult: float = 1.5
    default_risk_reward: float = 2.0


def run_deterministic_backtest(
    *,
    configuration: dict[str, Any],
    candles: Sequence[CandleLike],
    instrument: str = "XAUUSD",
    timeframe: str = "H1",
    options: BacktestOptions | None = None,
    data_mode: str = "database",
    source: str = "mt5",
) -> dict[str, Any]:
    """
    Replay a validated strategy configuration bar-by-bar over completed OHLCV candles.

    Execution rules (strictly non-repainting):
    - Signals are evaluated on bar i close using candles[:i+1].
    - Entries execute at bar i close (with half-spread + slippage cost).
    - Stop-loss and take-profit are checked conservatively on subsequent bars (SL checked before TP if both touched in the same bar).
    - Opposite signal closes an open position at bar close.
    """
    cfg = validate_strategy_configuration(configuration)
    opts = options or BacktestOptions()

    warmup = required_candles_for_configuration(cfg)
    if len(candles) < warmup + 5:
        raise StrategyEvaluationError(
            f"Insufficient candles for backtest: need at least {warmup + 5}, got {len(candles)}"
        )

    equity = float(opts.initial_equity)
    peak_equity = equity
    max_drawdown_pct = 0.0

    open_trade: dict[str, Any] | None = None
    trades: list[dict[str, Any]] = []
    signals_out: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    returns: list[float] = []

    half_spread = opts.spread_dollars / 2.0
    cost_per_side = half_spread + opts.slippage_dollars

    def close_position(
        trade: dict[str, Any],
        raw_exit_price: float,
        exit_time: str,
        exit_reason: str,
    ) -> None:
        nonlocal equity, peak_equity, max_drawdown_pct
        side = trade["side"]
        entry_price = trade["entry_price"]
        size_oz = trade["size_oz"]
        if side == "BUY":
            fill_exit = raw_exit_price - cost_per_side
            gross_pnl = (fill_exit - entry_price) * size_oz
        else:
            fill_exit = raw_exit_price + cost_per_side
            gross_pnl = (entry_price - fill_exit) * size_oz

        fees = opts.commission_per_oz * size_oz * 2.0
        net_pnl = gross_pnl - fees
        risk_dollars = trade["risk_dollars"]
        r_mult = net_pnl / risk_dollars if risk_dollars > 0 else 0.0

        prev_equity = equity
        equity += net_pnl
        if prev_equity > 0:
            returns.append(net_pnl / prev_equity)
        if equity > peak_equity:
            peak_equity = equity
        dd_pct = ((peak_equity - equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0
        if dd_pct > max_drawdown_pct:
            max_drawdown_pct = dd_pct

        trades.append({
            "entry_time": trade["entry_time"],
            "exit_time": exit_time,
            "side": side,
            "entry_price": round(entry_price, 3),
            "exit_price": round(fill_exit, 3),
            "stop_loss": round(trade["stop_loss"], 3),
            "take_profit": round(trade["take_profit"], 3),
            "size_oz": round(size_oz, 3),
            "gross_pnl": round(gross_pnl, 2),
            "fees": round(fees, 2),
            "net_pnl": round(net_pnl, 2),
            "r_multiple": round(r_mult, 2),
            "exit_reason": exit_reason,
        })

    for i in range(warmup - 1, len(candles)):
        bar = candles[i]
        bar_ts = bar.timestamp.isoformat()
        high = float(bar.high)
        low = float(bar.low)
        close = float(bar.close)

        # 1. Manage existing position intrabar (conservative: check SL before TP)
        if open_trade is not None:
            if open_trade["side"] == "BUY":
                if low <= open_trade["stop_loss"]:
                    close_position(open_trade, open_trade["stop_loss"], bar_ts, "Stop Loss")
                    open_trade = None
                elif high >= open_trade["take_profit"]:
                    close_position(open_trade, open_trade["take_profit"], bar_ts, "Take Profit")
                    open_trade = None
            else:
                if high >= open_trade["stop_loss"]:
                    close_position(open_trade, open_trade["stop_loss"], bar_ts, "Stop Loss")
                    open_trade = None
                elif low <= open_trade["take_profit"]:
                    close_position(open_trade, open_trade["take_profit"], bar_ts, "Take Profit")
                    open_trade = None

        # 2. Evaluate strategy on completed bar i
        window_start = max(0, i - max(warmup + 25, 120))
        window = candles[window_start : i + 1]
        evaluated = evaluate_strategy_candles(
            strategy_id=1,
            strategy_version=1,
            instrument=instrument,
            configuration=cfg,
            candles=window,
            evaluated_at=bar.timestamp,
        )

        if evaluated.action in (SignalAction.BUY, SignalAction.SELL):
            action_str = evaluated.action.value
            signals_out.append({
                "timestamp": bar_ts,
                "action": action_str,
                "price": round(close, 3),
                "reason": evaluated.reason,
            })

            # Close opposite position on reversal signal
            if open_trade is not None and open_trade["side"] != action_str:
                close_position(open_trade, close, bar_ts, "Opposite Signal")
                open_trade = None

            # Open new position if flat and equity positive
            if open_trade is None and equity > 100.0:
                fill_entry = close + cost_per_side if action_str == "BUY" else close - cost_per_side
                atr = compute_atr(window[-30:], 14) or max(close * 0.002, 1.0)

                if evaluated.proposed_stop_loss is not None:
                    sl = float(evaluated.proposed_stop_loss)
                else:
                    sl = (
                        fill_entry - atr * opts.default_atr_stop_mult
                        if action_str == "BUY"
                        else fill_entry + atr * opts.default_atr_stop_mult
                    )

                stop_dist = abs(fill_entry - sl)
                if stop_dist < 0.25:
                    stop_dist = max(atr * opts.default_atr_stop_mult, 1.0)
                    sl = fill_entry - stop_dist if action_str == "BUY" else fill_entry + stop_dist

                if evaluated.proposed_take_profit is not None:
                    tp = float(evaluated.proposed_take_profit)
                else:
                    rr = float(cfg.get("risk_reward", opts.default_risk_reward))
                    tp = fill_entry + stop_dist * rr if action_str == "BUY" else fill_entry - stop_dist * rr

                risk_dollars = equity * (opts.risk_per_trade_pct / 100.0)
                size_oz = max(0.01, min(risk_dollars / stop_dist, 100.0))

                open_trade = {
                    "side": action_str,
                    "entry_time": bar_ts,
                    "entry_price": fill_entry,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "size_oz": size_oz,
                    "risk_dollars": risk_dollars,
                }

        dd_now = ((peak_equity - equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0
        equity_curve.append({
            "timestamp": bar_ts,
            "equity": round(equity, 2),
            "drawdown_pct": round(dd_now, 2),
        })

    # Close any open position at the final bar close
    if open_trade is not None:
        last_bar = candles[-1]
        close_position(open_trade, float(last_bar.close), last_bar.timestamp.isoformat(), "End of Sample")
        if equity_curve:
            dd_now = ((peak_equity - equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0
            equity_curve[-1]["equity"] = round(equity, 2)
            equity_curve[-1]["drawdown_pct"] = round(dd_now, 2)

    total_trades = len(trades)
    winners = [t for t in trades if t["net_pnl"] > 0]
    losers = [t for t in trades if t["net_pnl"] <= 0]
    gross_profit = sum(t["net_pnl"] for t in winners)
    gross_loss = abs(sum(t["net_pnl"] for t in losers))
    realized_pnl = equity - opts.initial_equity
    net_return_pct = (realized_pnl / opts.initial_equity * 100.0) if opts.initial_equity > 0 else 0.0
    win_rate_pct = (len(winners) / total_trades * 100.0) if total_trades > 0 else 0.0
    profit_factor = (
        round(gross_profit / gross_loss, 2)
        if gross_loss > 0
        else (round(gross_profit, 2) if gross_profit > 0 else 0.0)
    )
    avg_r = (
        sum(t["r_multiple"] for t in trades) / total_trades
        if total_trades > 0
        else 0.0
    )

    sharpe = 0.0
    if len(returns) >= 2:
        mean_r = sum(returns) / len(returns)
        var_r = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
        std_r = math.sqrt(var_r)
        if std_r > 0:
            sharpe = (mean_r / std_r) * math.sqrt(min(len(returns), 252))

    # Downsample equity curve to max 160 points for crisp UI sparklines/charts
    if len(equity_curve) > 160:
        step = len(equity_curve) / 160
        sampled_curve = [equity_curve[int(k * step)] for k in range(159)]
        sampled_curve.append(equity_curve[-1])
    else:
        sampled_curve = equity_curve

    return {
        "instrument": instrument,
        "timeframe": timeframe,
        "source": source,
        "data_mode": data_mode,
        "candles_evaluated": len(candles),
        "configuration": cfg,
        "rules": describe_strategy_rules(cfg),
        "metrics": {
            "initial_equity": round(opts.initial_equity, 2),
            "final_equity": round(equity, 2),
            "realized_pnl": round(realized_pnl, 2),
            "net_return_pct": round(net_return_pct, 2),
            "win_rate_pct": round(win_rate_pct, 2),
            "total_trades": total_trades,
            "winning_trades": len(winners),
            "losing_trades": len(losers),
            "profit_factor": profit_factor,
            "max_drawdown_pct": round(max_drawdown_pct, 2),
            "sharpe_ratio": round(sharpe, 2),
            "avg_r_multiple": round(avg_r, 2),
            "start_timestamp": candles[0].timestamp.isoformat(),
            "end_timestamp": candles[-1].timestamp.isoformat(),
        },
        "equity_curve": sampled_curve,
        "signals": signals_out[-120:],
        "trades": trades[-100:],
    }
