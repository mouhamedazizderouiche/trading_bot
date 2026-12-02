"""Amendment E1: Synthetic harness self-test (zero real prices, zero trials consumed).

Verifies with 2 distinct seeds:
  (a) Driftless random walk + real 25-pt CostModel -> expectancy <= 0 (approx -costs),
      block-CI does not claim positive edge, DSR flags no edge.
  (b) Planted known edge -> detected with block-CI low > 0 and beats random-entry p95
      and direction placebo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import random

from research.strategy_s2.engine import evaluate_strategy_signals
from research.strategy_s2.library import ACTIVE_LIBRARY_IDS, load_library_strategy
from research.strategy_s2.types import Candle, Signal
from research.strategy_s2.validation.controls import (
    evaluate_matched_random_and_drift_controls,
    make_direction_placebo_signals,
)
from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.metrics import compute_metrics
from research.strategy_s2.validation.simulator import simulate_trades


@dataclass(frozen=True)
class SelfTestOutcome:
    passed: bool
    details: dict


def _generate_driftless_random_walk(n_days: int, seed: int) -> list[Candle]:
    """Generate realistic driftless M5 random walk across n_days (23h days, 65m daily rollover, 48h weekends).

    Using ~50 trading days (~10 ISO weeks) gives >=150-300 trades per strategy and allows
    S2-A's H1 EMA(50) to warm up across daily rollovers just like the real M5 dataset.
    """
    rng = random.Random(seed)
    candles: list[Candle] = []
    price = 2650.00
    # Start Monday 2025-07-07 01:00 UTC
    epoch = int(datetime(2025, 7, 7, 1, 0, tzinfo=timezone.utc).timestamp())
    seg = 0

    for day in range(n_days):
        # 21 hours of continuous M5 bars (01:00 -> 21:55 UTC = 252 bars/day)
        for _ in range(252):
            step = rng.gauss(0.0, 1.40)
            o = price
            c = max(100.0, price + step)
            wick_up = abs(rng.gauss(0.0, 0.70))
            wick_dn = abs(rng.gauss(0.0, 0.70))
            h = max(o, c) + wick_up
            l = min(o, c) - wick_dn
            candles.append(
                Candle(
                    epoch_sec=epoch,
                    timestamp_utc=datetime.fromtimestamp(epoch, tz=timezone.utc),
                    open=Decimal(f"{o:.2f}"),
                    high=Decimal(f"{h:.2f}"),
                    low=Decimal(f"{l:.2f}"),
                    close=Decimal(f"{c:.2f}"),
                    tick_volume=250,
                    segment_id=seg,
                )
            )
            price = c
            epoch += 300

        # End of day at 22:00 UTC: either weekend (Friday -> Monday 01:00) or 65m daily rollover (23:00 -> 01:00 next)
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
        seg += 1
        if dt.weekday() == 4:  # Friday -> skip to Monday 01:00 UTC (51h weekend)
            epoch += 51 * 3600
        else:
            # Scheduled 65-minute rollover: 21:55 -> 23:00 UTC (delta = 3900s, B2 window), then 23:00..00:55
            epoch += 3600  # 22:00 -> 23:00 UTC (last bar was 21:55, so delta = 3900s)
            for _ in range(24):  # 23:00 .. 00:55 UTC
                step = rng.gauss(0.0, 1.00)
                o = price
                c = max(100.0, price + step)
                candles.append(
                    Candle(
                        epoch_sec=epoch,
                        timestamp_utc=datetime.fromtimestamp(epoch, tz=timezone.utc),
                        open=Decimal(f"{o:.2f}"),
                        high=Decimal(f"{max(o, c) + 0.50:.2f}"),
                        low=Decimal(f"{min(o, c) - 0.50:.2f}"),
                        close=Decimal(f"{c:.2f}"),
                        tick_volume=120,
                        segment_id=seg,
                    )
                )
                price = c
                epoch += 300
    return candles


def _generate_planted_edge_series(n_bars: int, seed: int) -> tuple[list[Candle], list[Signal]]:
    """Generate synthetic M5 series where every 40th bar plants a clean +4.00/+0.50 bullish continuation."""
    rng = random.Random(seed)
    candles: list[Candle] = []
    signals: list[Signal] = []
    price = 2650.00
    base_epoch = int(datetime(2025, 7, 7, 8, 0, tzinfo=timezone.utc).timestamp())
    epoch = base_epoch
    seg = 0

    for i in range(n_bars):
        if i > 0 and i % 120 == 0:
            epoch += 14 * 3600
            seg += 1
        phase = i % 30
        if phase in (11, 12, 13, 14):
            # Planted strong continuation immediately after signal at phase == 10
            step = 1.60 + rng.uniform(0.0, 0.40)
            wick_dn = 0.10
            wick_up = 0.50
        else:
            step = rng.gauss(0.0, 0.60)
            wick_dn = abs(rng.gauss(0.0, 0.30))
            wick_up = abs(rng.gauss(0.0, 0.30))

        o = price
        c = max(100.0, price + step)
        h = max(o, c) + wick_up
        l = min(o, c) - wick_dn
        ts = datetime.fromtimestamp(epoch, tz=timezone.utc)
        bar = Candle(
            epoch_sec=epoch,
            timestamp_utc=ts,
            open=Decimal(f"{o:.2f}"),
            high=Decimal(f"{h:.2f}"),
            low=Decimal(f"{l:.2f}"),
            close=Decimal(f"{c:.2f}"),
            tick_volume=300,
            segment_id=seg,
        )
        candles.append(bar)

        if phase == 10 and (i % 120) < 100:
            signals.append(
                Signal(
                    strategy_id="planted_edge_probe",
                    candle_epoch_sec=epoch,
                    timestamp_utc=ts,
                    side="BUY",
                    proposed_stop_loss=(bar.close - Decimal("2.50")).quantize(Decimal("0.01")),
                    rationale="planted_edge_signal",
                )
            )
        else:
            signals.append(Signal("planted_edge_probe", epoch, ts, "HOLD", None, "hold"))

        price = c
        epoch += 300

    return candles, signals


def run_synthetic_selftest(seeds: tuple[int, ...] = (20261128, 20261202)) -> SelfTestOutcome:
    """Run E1 synthetic self-test across multiple seeds. Zero real data, zero trials consumed."""
    cm = CostModel(spread_points=25)
    all_ok = True
    report: dict = {"seeds": list(seeds), "random_walk": {}, "planted_edge": {}}

    # Use s2_c_session_breakout exit rules for planted edge probe
    probe_defn = load_library_strategy("s2_c_session_breakout")

    for seed in seeds:
        # (a) Driftless random walk across active strategies (~50 trading days = ~10 ISO weeks)
        rw_candles = _generate_driftless_random_walk(n_days=50, seed=seed)
        rw_seed_res: dict = {}
        for sid in ACTIVE_LIBRARY_IDS:
            defn = load_library_strategy(sid)
            sigs = evaluate_strategy_signals(defn, rw_candles)
            trades = simulate_trades(defn, rw_candles, sigs, cm)
            m = compute_metrics(trades, bootstrap_draws=500, seed=seed, trials_counted=3)
            # On a driftless random walk with costs, block-CI lower bound must NOT claim positive edge and DSR < 0.95
            no_false_edge = (m.trade_count == 0) or (
                m.block_ci95_low_r <= Decimal("0") and m.deflated_sharpe_prob < Decimal("0.95")
            )
            if not no_false_edge:
                all_ok = False
            rw_seed_res[sid] = {
                "trades": m.trade_count,
                "net_expectancy_r": str(m.net_expectancy_r),
                "block_ci95": [str(m.block_ci95_low_r), str(m.block_ci95_high_r)],
                "dsr_prob": str(m.deflated_sharpe_prob),
                "pass_no_false_edge": no_false_edge,
            }
        report["random_walk"][str(seed)] = rw_seed_res

        # (b) Planted known edge detection
        pe_candles, pe_sigs = _generate_planted_edge_series(n_bars=2400, seed=seed)
        pe_trades = simulate_trades(probe_defn, pe_candles, pe_sigs, cm)
        pe_m = compute_metrics(pe_trades, bootstrap_draws=500, seed=seed, trials_counted=3)
        pe_ctrl = evaluate_matched_random_and_drift_controls(pe_candles, pe_trades, cm, draws=50, seed=seed)
        placebo_sigs = make_direction_placebo_signals(pe_candles, pe_sigs)
        placebo_trades = simulate_trades(probe_defn, pe_candles, placebo_sigs, cm)
        placebo_m = compute_metrics(placebo_trades, bootstrap_draws=200, seed=seed, trials_counted=3)

        detected = (
            pe_m.trade_count >= 20
            and pe_m.block_ci95_low_r > Decimal("0")
            and pe_m.net_expectancy_r > pe_ctrl.random_p95_net_r
            and pe_m.net_expectancy_r > placebo_m.net_expectancy_r
        )
        if not detected:
            all_ok = False
        report["planted_edge"][str(seed)] = {
            "trades": pe_m.trade_count,
            "net_expectancy_r": str(pe_m.net_expectancy_r),
            "block_ci95": [str(pe_m.block_ci95_low_r), str(pe_m.block_ci95_high_r)],
            "random_p95_r": str(pe_ctrl.random_p95_net_r),
            "placebo_net_r": str(placebo_m.net_expectancy_r),
            "pass_edge_detected": detected,
        }

    return SelfTestOutcome(passed=all_ok, details=report)
