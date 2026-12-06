"""Stage S3 — Trial #7 of 41: S3-D-v2 (H4/D1 Breakout + Base-Rate Calibrated WF AI Meta-Labeler).

Single pre-declared change from Trial #6 (s3d_h4_ai_metalabel.py):
  - Replace hardcoded P(win) >= 0.50 with strictly causal training-set base rate
    threshold = mean(y_train) (computed ONLY on trades with exit_epoch < Jan 1 Y - 7d purge).
  - Zero free parameters, zero lookahead, Validation & OOS (2026-04-01+) remain 100% locked.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path

import numpy as np

from research.strategy_s3.s3a_asian_breakout import (
    EXPECTED_H1_SHA256,
    H1_CSV,
    load_h1_bars,
    sha256_file,
)
from research.strategy_s3.s3d_h4_ai_metalabel import (
    PURGE_GAP_SEC,
    WF_OOS_START_YEAR,
    CandidateTrade,
    fit_l2_logistic,
    generate_candidate_trades,
    matched_random_p95_h4,
    month_block_bootstrap_ci,
    predict_l2_logistic,
    rebuild_utc_h4,
    summarize,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "results" / "s3" / "trial7_s3d_v2_base_rate"


def apply_base_rate_wf_metalabeler(
    trades: list[CandidateTrade],
    *,
    oos_start_year: int = WF_OOS_START_YEAR,
) -> tuple[list[CandidateTrade], list[CandidateTrade]]:
    """Expanding Walk-Forward AI filter using causal train_base_rate as cutoff (zero tuned params)."""
    oos_unfiltered = [t for t in trades if t.entry_year >= oos_start_year]
    ai_selected: list[CandidateTrade] = []

    years = sorted({t.entry_year for t in oos_unfiltered})
    for yr in years:
        cutoff_epoch = int(datetime(yr, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp()) - PURGE_GAP_SEC
        train_set = [t for t in trades if t.exit_epoch < cutoff_epoch]
        test_set = [t for t in oos_unfiltered if t.entry_year == yr]
        if len(train_set) < 30 or not test_set:
            continue

        X_tr = np.array([t.features for t in train_set], dtype=np.float64)
        y_tr = np.array([1.0 if t.net_r > 0.0 else 0.0 for t in train_set], dtype=np.float64)
        base_rate = float(y_tr.mean())
        w, b, mean, std = fit_l2_logistic(X_tr, y_tr)

        X_te = np.array([t.features for t in test_set], dtype=np.float64)
        probs = predict_l2_logistic(X_te, w, b, mean, std)
        for t, prob in zip(test_set, probs):
            if float(prob) >= base_rate:
                ai_selected.append(t)

    return oos_unfiltered, ai_selected


def run_trial7() -> dict:
    actual_sha = sha256_file(H1_CSV)
    if actual_sha != EXPECTED_H1_SHA256:
        raise RuntimeError(f"H1 CSV SHA-256 mismatch: {actual_sha}")

    h1_bars = load_h1_bars(H1_CSV)
    h4_bars = rebuild_utc_h4(h1_bars)

    cand_1x = generate_candidate_trades(h4_bars, spread_mult=1.0, swap_mult=1.0)
    cand_2x = generate_candidate_trades(h4_bars, spread_mult=2.0, swap_mult=2.0)

    base_oos_1x, ai_oos_1x = apply_base_rate_wf_metalabeler(cand_1x)
    _, ai_oos_2x = apply_base_rate_wf_metalabeler(cand_2x)

    s_base = summarize(base_oos_1x)
    s_ai_1x = summarize(ai_oos_1x)
    s_ai_2x = summarize(ai_oos_2x)
    ci_low, ci_high = month_block_bootstrap_ci(ai_oos_1x)
    ci2_low, ci2_high = month_block_bootstrap_ci(ai_oos_2x)
    rand_ctrl = matched_random_p95_h4(h4_bars, ai_oos_1x)

    buys = summarize([t for t in ai_oos_1x if t.side == "BUY"])
    sells = summarize([t for t in ai_oos_1x if t.side == "SELL"])

    by_year: dict[int, float] = defaultdict(float)
    for t in ai_oos_1x:
        by_year[t.entry_year] += t.net_r
    full_years = list(range(2009, 2025))
    pos_years = sum(1 for y in full_years if by_year[y] > 0)

    gates = {
        "G1_min_trades_300": s_ai_1x["n"] >= 300,
        "G2_net_exp_gt_0.10R": s_ai_1x["net_exp_r"] > 0.10,
        "G3_ci95_low_gt_0": ci_low > 0.0,
        "G4_beats_random_p95": s_ai_1x["net_exp_r"] > rand_ctrl["p95"],
        "G5_2x_cost_stress_positive": s_ai_2x["net_exp_r"] > 0.0,
        "G6_pos_years_ge_60pct": pos_years >= math.ceil(0.60 * len(full_years)),
        "G7_both_sides_non_destructive": (buys["net_exp_r"] > 0.0) and (sells["net_exp_r"] >= -0.02),
    }
    verdict = "PASS_PRIMARY_CANDIDATE" if all(gates.values()) else ("INCONCLUSIVE" if ci_low <= 0.0 <= ci_high else "FAIL_PRIMARY")

    summary = {
        "trial_number": 7,
        "strategy_id": "s3_d_v2_base_rate_metalabel",
        "protocol": "v2.2",
        "h1_csv_sha256": actual_sha,
        "window": "WF OOS 2009-01-01 -> 2025-06-19 (2005-2008 warmup; Validation & OOS locked)",
        "base_unfiltered_oos": s_base,
        "ai_filtered_1x": {**s_ai_1x, "ci95": [ci_low, ci_high], "r_per_year": s_ai_1x["total_r"] / 16.47},
        "ai_filtered_2x_cost": {**s_ai_2x, "ci95": [ci2_low, ci2_high]},
        "matched_random_200": rand_ctrl,
        "long_split": buys,
        "short_split": sells,
        "positive_full_years": f"{pos_years}/{len(full_years)}",
        "gates": gates,
        "verdict": verdict,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_trial7(), indent=2))
