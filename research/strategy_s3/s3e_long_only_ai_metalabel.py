"""Stage S3 — Trial #8 of 41: S3-E (Long-Only H4/D1 Breakout + Cash-in-Downtrend + Purged WF AI).

Protocol v2.3 rules:
  - Explicit Long-Only structure: BUY on H4 close > Donchian(20) high when prior D1 close > EMA20_D1;
    100% CASH during D1 downtrends (no shorting into gold macro squeezes).
  - Risk: 2.0x ATR_H4(14) initial stop & monotonic Chandelier trail, 30 H4-bar (5-day) max hold cap.
  - AI Meta-Labeler: L2-regularized Logistic Regression on 5 stationary features, trained strictly via
    Purged Expanding Walk-Forward (exit_epoch < Jan 1 Y - 7-day purge gap), cutoff = causal train base rate.
  - Strict Anti-Bull-Drift Control: observed expectancy must beat 95th percentile of 200 matched
    LONG-ONLY random BUY draws (same years & holding bars).
  - ZERO Validation (2026-04-01+) or OOS (2026-08-01+) contact.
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
OUT_DIR = REPO_ROOT / "results" / "s3" / "trial8_s3e_long_only_ai"


def apply_long_only_wf_ai(
    all_trades: list[CandidateTrade],
    *,
    oos_start_year: int = WF_OOS_START_YEAR,
) -> tuple[list[CandidateTrade], list[CandidateTrade]]:
    """Filter strictly to BUY candidates and apply Purged Expanding WF AI Meta-Labeler."""
    long_trades = [t for t in all_trades if t.side == "BUY"]
    oos_unfiltered = [t for t in long_trades if t.entry_year >= oos_start_year]
    ai_selected: list[CandidateTrade] = []

    years = sorted({t.entry_year for t in oos_unfiltered})
    for yr in years:
        cutoff_epoch = int(datetime(yr, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp()) - PURGE_GAP_SEC
        train_set = [t for t in long_trades if t.exit_epoch < cutoff_epoch]
        test_set = [t for t in oos_unfiltered if t.entry_year == yr]
        if len(train_set) < 30 or not test_set:
            continue

        # 5 stationary features (drop constant side_sign)
        X_tr = np.array([t.features[:5] for t in train_set], dtype=np.float64)
        y_tr = np.array([1.0 if t.net_r > 0.0 else 0.0 for t in train_set], dtype=np.float64)
        base_rate = float(y_tr.mean())
        w, b, mean, std = fit_l2_logistic(X_tr, y_tr)

        X_te = np.array([t.features[:5] for t in test_set], dtype=np.float64)
        probs = predict_l2_logistic(X_te, w, b, mean, std)
        for t, prob in zip(test_set, probs):
            if float(prob) >= base_rate:
                ai_selected.append(t)

    return oos_unfiltered, ai_selected


def run_trial8() -> dict:
    actual_sha = sha256_file(H1_CSV)
    if actual_sha != EXPECTED_H1_SHA256:
        raise RuntimeError(f"H1 CSV SHA-256 mismatch: {actual_sha}")

    h1_bars = load_h1_bars(H1_CSV)
    h4_bars = rebuild_utc_h4(h1_bars)

    cand_1x = generate_candidate_trades(h4_bars, spread_mult=1.0, swap_mult=1.0)
    cand_2x = generate_candidate_trades(h4_bars, spread_mult=2.0, swap_mult=2.0)

    base_oos_1x, ai_oos_1x = apply_long_only_wf_ai(cand_1x)
    _, ai_oos_2x = apply_long_only_wf_ai(cand_2x)

    s_base = summarize(base_oos_1x)
    s_ai_1x = summarize(ai_oos_1x)
    s_ai_2x = summarize(ai_oos_2x)
    ci_low, ci_high = month_block_bootstrap_ci(ai_oos_1x)
    ci2_low, ci2_high = month_block_bootstrap_ci(ai_oos_2x)
    # Matched LONG-ONLY random BUY control (same years + holding bars)
    rand_ctrl = matched_random_p95_h4(h4_bars, ai_oos_1x)

    by_year: dict[int, float] = defaultdict(float)
    for t in ai_oos_1x:
        by_year[t.entry_year] += t.net_r
    full_years = list(range(2009, 2025))
    pos_years = sum(1 for y in full_years if by_year[y] > 0)
    yearly_r = {str(y): round(by_year[y], 3) for y in full_years}

    bear_2012_2015 = summarize([t for t in ai_oos_1x if 2012 <= t.entry_year <= 2015])
    modern_2019_2025 = summarize([t for t in ai_oos_1x if t.entry_year >= 2019])

    gates = {
        "G1_min_trades_300": s_ai_1x["n"] >= 300,
        "G2_net_exp_gt_0.10R": s_ai_1x["net_exp_r"] > 0.10,
        "G3_ci95_low_gt_0": ci_low > 0.0,
        "G4_beats_long_only_random_p95": s_ai_1x["net_exp_r"] > rand_ctrl["p95"],
        "G5_2x_cost_stress_positive": s_ai_2x["net_exp_r"] > 0.0,
        "G6_pos_years_ge_60pct": pos_years >= math.ceil(0.60 * len(full_years)),
    }
    verdict = "PASS_PRIMARY_CANDIDATE" if all(gates.values()) else ("INCONCLUSIVE" if ci_low <= 0.0 <= ci_high else "FAIL_PRIMARY")

    summary = {
        "trial_number": 8,
        "strategy_id": "s3_e_long_only_h4_ai_metalabel",
        "protocol": "v2.3",
        "h1_csv_sha256": actual_sha,
        "window": "WF OOS 2009-01-01 -> 2025-06-19 (2005-2008 warmup; Validation & OOS locked)",
        "base_long_only_oos": s_base,
        "ai_filtered_1x": {**s_ai_1x, "ci95": [ci_low, ci_high], "r_per_year": s_ai_1x["total_r"] / 16.47},
        "ai_filtered_2x_cost": {**s_ai_2x, "ci95": [ci2_low, ci2_high]},
        "matched_long_only_random_200": rand_ctrl,
        "bear_market_2012_2015": bear_2012_2015,
        "modern_2019_2025": modern_2019_2025,
        "positive_full_years": f"{pos_years}/{len(full_years)}",
        "yearly_r": yearly_r,
        "gates": gates,
        "verdict": verdict,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_trial8(), indent=2))
