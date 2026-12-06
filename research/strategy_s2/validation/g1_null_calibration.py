"""G1: F1 Null Calibration Check (>= 300 seeds, ZERO real data, ZERO trials consumed).

Measures the empirical one-sided false-positive rate (block_ci95_low_r > 0) of the
ISO-week block bootstrap (B=2000) under a true +0.00R net edge at 740 trades across
37 ISO weeks with the real 25-pt CostModel. Target: ~2.5% one-sided (must be <= 5.0%).
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
from statistics import mean

from research.strategy_s2.validation.costs import CostModel
from research.strategy_s2.validation.metrics import compute_metrics
from research.strategy_s2.validation.power_test import (
    BOOTSTRAP_DRAWS,
    ISO_WEEKS,
    TRADES_PER_RUN,
    _PROBE_DEFN,
    _generate_planted_weak_edge_series,
)
from research.strategy_s2.validation.simulator import simulate_trades

REPO_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = REPO_ROOT / "results" / "s2" / "g1_null_calibration"
N_SEEDS = 300
SEEDS: tuple[int, ...] = tuple(20262000 + i for i in range(N_SEEDS))


def _wilson_ci95(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    z = 1.959963984540054
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)) / denom
    return round(100.0 * max(0.0, center - half), 2), round(100.0 * min(1.0, center + half), 2)


def run_null_calibration() -> dict:
    cm = CostModel(spread_points=25)
    block_fp = 0
    plain_fp = 0
    net_rs: list[float] = []
    sigmas: list[float] = []
    block_lows: list[float] = []

    for seed in SEEDS:
        candles, sigs = _generate_planted_weak_edge_series(0.0, seed, cm)
        trades = simulate_trades(_PROBE_DEFN, candles, sigs, cm)
        m = compute_metrics(trades, bootstrap_draws=BOOTSTRAP_DRAWS, seed=seed, trials_counted=3)
        rs = [float(t.net_r) for t in trades]
        mu = mean(rs)
        sigma = math.sqrt(sum((x - mu) ** 2 for x in rs) / (len(rs) - 1))

        net_rs.append(float(m.net_expectancy_r))
        sigmas.append(sigma)
        block_lows.append(float(m.block_ci95_low_r))

        if m.block_ci95_low_r > Decimal("0"):
            block_fp += 1
        if m.ci95_low_r > Decimal("0"):
            plain_fp += 1

    blk_rate = round(100.0 * block_fp / N_SEEDS, 2)
    pln_rate = round(100.0 * plain_fp / N_SEEDS, 2)
    return {
        "test": "G1_null_calibration_300_seeds",
        "real_data_used": False,
        "trials_consumed": 0,
        "target_net_edge_r": 0.0,
        "n_seeds": N_SEEDS,
        "trades_per_run": TRADES_PER_RUN,
        "iso_weeks": ISO_WEEKS,
        "bootstrap_draws": BOOTSTRAP_DRAWS,
        "cost_model": "25pt spread + 5pt/side slippage + $7.00/lot RT commission",
        "mean_realized_net_r": round(mean(net_rs), 5),
        "mean_sigma_r": round(mean(sigmas), 4),
        "block_false_positives": block_fp,
        "block_fpr_pct": blk_rate,
        "block_fpr_wilson95_pct": list(_wilson_ci95(block_fp, N_SEEDS)),
        "plain_false_positives": plain_fp,
        "plain_fpr_pct": pln_rate,
        "plain_fpr_wilson95_pct": list(_wilson_ci95(plain_fp, N_SEEDS)),
        "target_one_sided_fpr_pct": 2.5,
        "threshold_max_fpr_pct": 5.0,
        "pass_le_5pct": blk_rate <= 5.0,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    res = run_null_calibration()
    out_json = OUTPUT_DIR / "g1_null_calibration.json"
    out_json.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    h = hashlib.sha256(out_json.read_bytes()).hexdigest()
    (OUTPUT_DIR / "SHA256SUMS.txt").write_text(f"{h}  g1_null_calibration.json\n", encoding="utf-8")

    print(
        f"G1 Null Calibration ({N_SEEDS} seeds, {ISO_WEEKS} ISO weeks, {TRADES_PER_RUN} trades/run):\n"
        f"  mean_net_r={res['mean_realized_net_r']:+.5f}R | mean_sigma_r={res['mean_sigma_r']:.4f}\n"
        f"  Block-bootstrap FPR: {res['block_false_positives']}/{N_SEEDS} = {res['block_fpr_pct']:.2f}% "
        f"(95% Wilson CI: {res['block_fpr_wilson95_pct']}) | pass <= 5.0%: {res['pass_le_5pct']}\n"
        f"  Plain-bootstrap FPR: {res['plain_false_positives']}/{N_SEEDS} = {res['plain_fpr_pct']:.2f}% "
        f"(95% Wilson CI: {res['plain_fpr_wilson95_pct']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
