"""F1: Synthetic Harness Power Test (ZERO real data, ZERO trials consumed).

Plants calibrated weak edges (+0.00R null check, +0.05R, +0.10R, +0.15R, +0.25R net per trade)
with realistic return noise (sigma_R in [1.0, 1.5]) at ~740 trades over ~37 ISO weeks using the
real causal `simulate_trades` engine, real 25-pt `CostModel`, and real ISO-week block bootstrap
(`B=2000`). Measures empirical detection rate (`block_ci95_low_r > 0`) per edge size to establish
the harness's measured minimum detectable edge (MDE).
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import mean

from research.strategy_s2.types import Candle, Signal
from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.metrics import compute_metrics, minimum_detectable_expectancy_r
from research.strategy_s2.validation.simulator import simulate_trades

REPO_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = REPO_ROOT / "results" / "s2" / "f1_power_test"

EDGE_LEVELS_R: tuple[float, ...] = (0.00, 0.05, 0.10, 0.15, 0.25)
SEEDS: tuple[int, ...] = tuple(20261200 + i for i in range(20))
TRADES_PER_RUN = 740
ISO_WEEKS = 37  # 20 trades/week * 37 weeks = 740 trades (~9 months, matching Training horizon)
TRADES_PER_WEEK = TRADES_PER_RUN // ISO_WEEKS
BOOTSTRAP_DRAWS = 2000

_PROBE_DEFN = {
    "strategy_id": "f1_synthetic_power_probe",
    "indicators": [],
    "exits": {
        "take_profit_r": 2.0,
        "partial_close_at_1r": {"enabled": False, "close_fraction": 0.5, "move_stop_to_breakeven_plus_cost": False},
        "trailing_stop": {"enabled": False, "activate_after_r": 1.0, "atr_alias": "atr_14", "atr_multiplier": 1.5},
        "time_stop_bars": 4,
        "time_stop_min_r": 99.0,  # Forces time-stop exit at bar 4 if neither TP nor SL hit
        "exit_on_opposite_signal": False,
        "close_on_calendar_boundary": False,
    },
    "session_filter": {
        "allowed_utc_windows": [{"start_utc": "00:00", "end_utc": "23:55"}],
        "exclude_rollover_22_01_utc": False,
    },
}


def _generate_planted_weak_edge_series(
    target_net_edge_r: float,
    seed: int,
    cost_model: CostModel,
) -> tuple[list[Candle], list[Signal]]:
    """Generate synthetic M5 bars & signals for 740 non-overlapping trades across 37 ISO weeks.

    Each trade has ~550-pt stop distance (matching S2-B's 548-pt median stop), runs through the
    real 25-pt CostModel (spread=25 pts, slip=5 pts/side, comm=$7/lot), and draws outcomes from a
    3-way mixture (TP +2R, SL -1R, time-stop N(0, 0.55R)) calibrated so E[net_R] == target_net_edge_r
    and sigma_R ~= 1.25-1.35.
    """
    rng = random.Random(seed)
    candles: list[Candle] = []
    signals: list[Signal] = []

    base_price = 2650.00
    raw_stop_dist = 5.50  # 550 points
    spread = float(cost_model.spread_price(datetime(2025, 7, 7, 10, 0, tzinfo=timezone.utc)))
    slip = float(cost_model.slippage_price_per_side)
    comm = float(cost_model.commission_price_rt)

    # For BUY: entry_fill = open + spread + slip; initial_risk = raw_stop_dist + spread + slip
    # Exit cost in R on TP/SL/TS = (slip + comm) / initial_risk
    initial_risk = raw_stop_dist + spread + slip
    exit_cost_r = (slip + comm) / initial_risk

    # Mixture probabilities: p_ts = 0.25 (zero-mean Gaussian R move, minus exit_cost_r)
    # E[net_R] = p_tp * (2.0 - exit_cost_r) + (0.75 - p_tp) * (-1.0 - exit_cost_r) + 0.25 * (-exit_cost_r)
    #          = 3.0 * p_tp - 0.75 - exit_cost_r
    p_ts = 0.25
    p_tp = (target_net_edge_r + 0.75 + exit_cost_r) / 3.0
    p_sl = 0.75 - p_tp
    assert 0.0 < p_tp < 0.75 and 0.0 < p_sl < 0.75

    # Start Monday 2025-07-07 08:00 UTC; advance 7 days per ISO week
    week0_epoch = int(datetime(2025, 7, 7, 8, 0, tzinfo=timezone.utc).timestamp())

    seg = 0
    for wk in range(ISO_WEEKS):
        epoch = week0_epoch + wk * 7 * 86400
        seg += 1
        for _ in range(TRADES_PER_WEEK):
            # 6 bars per trade block:
            # bar 0: signal bar (BUY at close)
            # bar 1: entry bar (fills at bar 1 open + spread + slip)
            # bar 2..4: outcome realization
            # bar 5: neutral cooldown bar
            entry_open = base_price + rng.gauss(0.0, 2.0)
            stop_price = round(entry_open - raw_stop_dist, 2)
            entry_fill = entry_open + spread + slip
            risk = entry_fill - stop_price
            tp_price = entry_fill + 2.0 * risk

            u = rng.random()
            if u < p_tp:
                outcome = "TP"
            elif u < p_tp + p_sl:
                outcome = "SL"
            else:
                outcome = "TS"
                ts_r = max(-0.85, min(1.85, rng.gauss(0.0, 0.55)))

            # Bar 0: signal bar
            ts0 = datetime.fromtimestamp(epoch, tz=timezone.utc)
            c0 = Candle(
                epoch_sec=epoch,
                timestamp_utc=ts0,
                open=Decimal(f"{entry_open:.2f}"),
                high=Decimal(f"{entry_open + 0.40:.2f}"),
                low=Decimal(f"{entry_open - 0.40:.2f}"),
                close=Decimal(f"{entry_open:.2f}"),
                tick_volume=200,
                segment_id=seg,
            )
            candles.append(c0)
            signals.append(
                Signal(
                    strategy_id="f1_synthetic_power_probe",
                    candle_epoch_sec=epoch,
                    timestamp_utc=ts0,
                    side="BUY",
                    proposed_stop_loss=Decimal(f"{stop_price:.2f}"),
                    rationale="f1_power_probe",
                )
            )
            epoch += 300

            # Bars 1..4: trade lifespan (bar 1 enters at open; bar 2 triggers TP/SL cleanly; or bar 4 time-stops)
            for b in range(1, 5):
                tsb = datetime.fromtimestamp(epoch, tz=timezone.utc)
                if b == 1:
                    # Entry bar: quiet inside SL and TP so fill happens cleanly at open
                    o = entry_open
                    c = entry_open
                    h = entry_open + 0.30
                    l = entry_open - 0.30
                elif b == 2 and outcome == "TP":
                    # Clean TP hit without touching SL
                    o = entry_open
                    h = tp_price + 0.25
                    l = entry_open - 0.20
                    c = tp_price
                elif b == 2 and outcome == "SL":
                    # Clean SL hit without touching TP
                    o = entry_open
                    h = entry_open + 0.20
                    l = stop_price - 0.25
                    c = stop_price
                elif b == 4 and outcome == "TS":
                    # Time-stop bar: closes at exact target Gaussian R inside (SL, TP)
                    target_close = entry_fill + ts_r * risk
                    o = entry_open
                    c = target_close
                    h = max(o, c) + 0.15
                    l = min(o, c) - 0.15
                else:
                    o = entry_open
                    c = entry_open
                    h = entry_open + 0.20
                    l = entry_open - 0.20

                candles.append(
                    Candle(
                        epoch_sec=epoch,
                        timestamp_utc=tsb,
                        open=Decimal(f"{o:.2f}"),
                        high=Decimal(f"{h:.2f}"),
                        low=Decimal(f"{l:.2f}"),
                        close=Decimal(f"{c:.2f}"),
                        tick_volume=200,
                        segment_id=seg,
                    )
                )
                signals.append(Signal("f1_synthetic_power_probe", epoch, tsb, "HOLD", None, "hold"))
                epoch += 300

            # Bar 5: cooldown bar
            ts5 = datetime.fromtimestamp(epoch, tz=timezone.utc)
            candles.append(
                Candle(
                    epoch_sec=epoch,
                    timestamp_utc=ts5,
                    open=Decimal(f"{entry_open:.2f}"),
                    high=Decimal(f"{entry_open + 0.20:.2f}"),
                    low=Decimal(f"{entry_open - 0.20:.2f}"),
                    close=Decimal(f"{entry_open:.2f}"),
                    tick_volume=200,
                    segment_id=seg,
                )
            )
            signals.append(Signal("f1_synthetic_power_probe", epoch, ts5, "HOLD", None, "hold"))
            epoch += 300

    return candles, signals


def run_power_test() -> dict:
    cm = CostModel(spread_points=25)
    summary_by_edge: dict[str, dict] = {}

    for edge in EDGE_LEVELS_R:
        key = f"{edge:+.2f}R"
        seed_runs: list[dict] = []
        block_detections = 0
        plain_detections = 0

        for seed in SEEDS:
            candles, sigs = _generate_planted_weak_edge_series(edge, seed, cm)
            trades = simulate_trades(_PROBE_DEFN, candles, sigs, cm)
            m = compute_metrics(trades, bootstrap_draws=BOOTSTRAP_DRAWS, seed=seed, trials_counted=3)
            rs = [float(t.net_r) for t in trades]
            mu = mean(rs)
            sigma = math.sqrt(sum((x - mu) ** 2 for x in rs) / (len(rs) - 1))

            blk_det = m.block_ci95_low_r > Decimal("0")
            pln_det = m.ci95_low_r > Decimal("0")
            if blk_det:
                block_detections += 1
            if pln_det:
                plain_detections += 1

            seed_runs.append(
                {
                    "seed": seed,
                    "trades": m.trade_count,
                    "net_expectancy_r": float(m.net_expectancy_r),
                    "sigma_r": round(sigma, 4),
                    "block_ci95": [float(m.block_ci95_low_r), float(m.block_ci95_high_r)],
                    "plain_ci95": [float(m.ci95_low_r), float(m.ci95_high_r)],
                    "detected_block": blk_det,
                    "detected_plain": pln_det,
                }
            )

        n_seeds = len(SEEDS)
        avg_sigma = mean(r["sigma_r"] for r in seed_runs)
        avg_net_r = mean(r["net_expectancy_r"] for r in seed_runs)
        avg_trades = mean(r["trades"] for r in seed_runs)
        summary_by_edge[key] = {
            "target_net_edge_r": edge,
            "seeds_count": n_seeds,
            "mean_trades": round(avg_trades, 1),
            "mean_realized_net_r": round(avg_net_r, 4),
            "mean_sigma_r": round(avg_sigma, 4),
            "block_detection_count": block_detections,
            "block_detection_rate_pct": round(100.0 * block_detections / n_seeds, 1),
            "plain_detection_count": plain_detections,
            "plain_detection_rate_pct": round(100.0 * plain_detections / n_seeds, 1),
            "analytical_mde_80pct_r": float(
                minimum_detectable_expectancy_r(int(avg_trades), Decimal(f"{avg_sigma:.4f}"))
            ),
            "seed_runs": seed_runs,
        }

    return {
        "test": "F1_synthetic_harness_power_test",
        "real_data_used": False,
        "trials_consumed": 0,
        "cost_model": "25pt spread + 5pt/side slippage + $7.00/lot RT commission (ESTIMATE_UNVERIFIED)",
        "trades_per_run": TRADES_PER_RUN,
        "iso_weeks": ISO_WEEKS,
        "bootstrap_draws": BOOTSTRAP_DRAWS,
        "seeds": list(SEEDS),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "results_by_edge": summary_by_edge,
    }


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report = run_power_test()
    out_json = OUTPUT_DIR / "f1_power_test.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Write SHA256SUMS.txt
    h = hashlib.sha256(out_json.read_bytes()).hexdigest()
    (OUTPUT_DIR / "SHA256SUMS.txt").write_text(f"{h}  f1_power_test.json\n", encoding="utf-8")

    print("F1 Synthetic Harness Power Test Complete (0 real data, 0 trials):")
    for k, v in report["results_by_edge"].items():
        print(
            f"  {k:>6s} | trades={v['mean_trades']:.0f} | mean_net={v['mean_realized_net_r']:+.4f}R "
            f"| sigma_R={v['mean_sigma_r']:.3f} | block_detect={v['block_detection_count']:2d}/{v['seeds_count']} "
            f"({v['block_detection_rate_pct']:5.1f}%) | plain_detect={v['plain_detection_count']:2d}/{v['seeds_count']} "
            f"({v['plain_detection_rate_pct']:5.1f}%) | analytical_MDE80={v['analytical_mde_80pct_r']:.4f}R"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
