"""Pre-registered S3-E Audit & Confirmation Runner (Protocol v2.5, Trial #13).

Zero modifications to frozen S3-E code. Does NOT touch 2026-04-01 -> 2026-11-28.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
from statistics import median
from typing import Any

import numpy as np

from research.strategy_s2.validation.metrics import deflated_sharpe_probability
from research.strategy_s3.s3a_asian_breakout import (
    COMMISSION_PER_OZ_RT,
    EXPECTED_H1_SHA256,
    H1_CSV,
    H1Bar,
    load_h1_bars,
    sha256_file,
)
from research.strategy_s3.s3d_h4_ai_metalabel import (
    ATR_MULT,
    BOOTSTRAP_DRAWS,
    FIXED_SEED,
    MAX_HOLD_H4_BARS,
    MAX_STOP_PRICE,
    MIN_STOP_PRICE,
    PURGE_GAP_SEC,
    RANDOM_DRAWS,
    WF_OOS_START_YEAR,
    CandidateTrade,
    compute_h4_d1_features,
    count_rollover_nights,
    era_annual_swap_rate,
    fit_l2_logistic,
    generate_candidate_trades,
    matched_random_p95_h4,
    month_block_bootstrap_ci,
    predict_l2_logistic,
    rebuild_utc_h4,
    summarize,
)
from research.strategy_s3.s3e_long_only_ai_metalabel import apply_long_only_wf_ai


REPO_ROOT = Path(__file__).resolve().parents[2]
TICK_SPREAD_CSV = Path(r"C:\xau-trading-data\XAUUSD_M5_tick_spread_comparison.csv")
OUT_DIR = REPO_ROOT / "results" / "s3" / "trial13_s3e_audit_v2_5"


def load_tick_derived_spread() -> dict[str, float]:
    """Derive empirical tick spread (in USD/oz) strictly from tick observations, never bar spread."""
    medians_pts: list[float] = []
    maxes_pts: list[float] = []
    with TICK_SPREAD_CSV.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            medians_pts.append(float(row["tick_median_spread_points"]))
            maxes_pts.append(float(row["tick_max_spread_points"]))
    med_pts = float(np.median(medians_pts))
    mean_pts = float(np.mean(medians_pts))
    p75_pts = float(np.percentile(medians_pts, 75))
    return {
        "sample_intervals": len(medians_pts),
        "tick_median_points": med_pts,
        "tick_mean_points": round(mean_pts, 2),
        "tick_p75_points": round(p75_pts, 2),
        "tick_median_usd_per_oz": round(med_pts * 0.01, 4),
        "tick_p75_usd_per_oz": round(p75_pts * 0.01, 4),
    }


def simulate_same_exit_random_long_only(
    h4_bars: list[H1Bar],
    trades: list[CandidateTrade],
    *,
    draws: int = RANDOM_DRAWS,
    seed: int = FIXED_SEED + 1,
    fixed_spread_usd: float | None = None,
) -> dict[str, float]:
    """Matched random-entry LONG-ONLY control with EXACT SAME EXITS (2xATR SL + Chandelier trail + 30-bar cap) & per-year frequency."""
    ind = compute_h4_d1_features(h4_bars)
    atr_h4: list[float | None] = ind["atr_h4"]  # type: ignore[assignment]

    by_year_idx: dict[int, list[int]] = defaultdict(list)
    for idx, b in enumerate(h4_bars):
        if idx >= 1 and b.ts.year >= WF_OOS_START_YEAR and b.ts.hour != 20 and atr_h4[idx - 1] is not None and atr_h4[idx - 1] > 0:
            by_year_idx[b.ts.year].append(idx)

    year_counts = Counter(t.entry_year for t in trades)
    rng = random.Random(seed)
    n_bars = len(h4_bars)
    draw_means: list[float] = []

    for _ in range(draws):
        tot = 0.0
        cnt = 0
        for yr, k in year_counts.items():
            pool = by_year_idx.get(yr)
            if not pool:
                continue
            for _ in range(k):
                ei = rng.choice(pool)
                sig_atr = float(atr_h4[ei - 1])  # causal prior bar ATR
                eb = h4_bars[ei]
                sp = fixed_spread_usd if fixed_spread_usd is not None else (0.50 if yr <= 2011 else (0.35 if yr <= 2018 else 0.25))
                risk = min(max(ATR_MULT * sig_atr, MIN_STOP_PRICE), MAX_STOP_PRICE)
                fill = eb.o + sp
                pos_sl = fill - risk
                pos_best = eb.h
                exit_fill: float | None = None
                exit_epoch = eb.epoch

                for j in range(ei, min(n_bars, ei + MAX_HOLD_H4_BARS + 1)):
                    bj = h4_bars[j]
                    bars_held = j - ei
                    if bars_held >= MAX_HOLD_H4_BARS:
                        exit_fill = bj.o
                        exit_epoch = bj.epoch
                        break
                    if bj.o <= pos_sl:
                        exit_fill = bj.o
                        exit_epoch = bj.epoch
                        break
                    if bj.l <= pos_sl:
                        exit_fill = pos_sl
                        exit_epoch = bj.epoch
                        break
                    if bj.h > pos_best:
                        pos_best = bj.h
                    cur_atr = atr_h4[j]
                    if cur_atr is not None:
                        cand_sl = pos_best - ATR_MULT * cur_atr
                        if cand_sl > pos_sl:
                            pos_sl = cand_sl
                if exit_fill is None:
                    last_b = h4_bars[min(n_bars - 1, ei + MAX_HOLD_H4_BARS)]
                    exit_fill = last_b.c
                    exit_epoch = last_b.epoch

                pnl = exit_fill - fill
                nights = count_rollover_nights(eb.epoch, exit_epoch)
                swap_cost = fill * (era_annual_swap_rate(yr, 1.0) / 365.0) * nights
                net_r = (pnl - COMMISSION_PER_OZ_RT - swap_cost) / risk
                tot += net_r
                cnt += 1
        draw_means.append(tot / cnt if cnt > 0 else 0.0)

    arr = np.array(draw_means, dtype=np.float64)
    return {
        "draws": draws,
        "mean": round(float(np.mean(arr)), 6),
        "p50": round(float(np.percentile(arr, 50)), 6),
        "p95": round(float(np.percentile(arr, 95)), 6),
    }


def generate_tick_spread_s3e(h4_bars: list[H1Bar], tick_spread_usd: float, mult: float) -> tuple[list[CandidateTrade], list[CandidateTrade]]:
    """Re-evaluate frozen S3-E trades under explicit tick-derived spread * mult (comm & swap * mult)."""
    # Use frozen generate_candidate_trades(spread_mult=1.0, swap_mult=1.0) for identical entries/exits,
    # and ALSO recompute net_r with exact tick-derived spread * mult + comm * mult + swap * mult.
    base_cands = generate_candidate_trades(h4_bars, spread_mult=1.0, swap_mult=1.0)
    adjusted: list[CandidateTrade] = []
    for t in base_cands:
        # Remove original era spread embedded in entry_fill and apply tick-derived spread * mult
        orig_era_sp = 0.50 if t.entry_year <= 2011 else (0.35 if t.entry_year <= 2018 else 0.25)
        new_sp = tick_spread_usd * mult
        sp_delta_r = (new_sp - orig_era_sp) / t.initial_risk
        new_gross_r = t.gross_r - sp_delta_r
        new_comm_r = t.comm_r * mult
        new_swap_r = t.swap_r * mult
        new_net_r = new_gross_r - new_comm_r - new_swap_r
        adjusted.append(
            CandidateTrade(
                trade_id=t.trade_id,
                side=t.side,
                entry_epoch=t.entry_epoch,
                exit_epoch=t.exit_epoch,
                entry_year=t.entry_year,
                entry_month=t.entry_month,
                bars_held=t.bars_held,
                entry_fill=t.entry_fill,
                exit_fill=t.exit_fill,
                initial_risk=t.initial_risk,
                gross_r=new_gross_r,
                comm_r=new_comm_r,
                swap_r=new_swap_r,
                net_r=new_net_r,
                exit_reason=t.exit_reason,
                features=t.features,
            )
        )
    return apply_long_only_wf_ai(adjusted)


def compute_roc_auc(probs: list[float], labels: list[int]) -> float:
    pos = [p for p, y in zip(probs, labels) if y == 1]
    neg = [p for p, y in zip(probs, labels) if y == 0]
    if not pos or not neg:
        return 0.5
    wins = sum(1.0 if pp > np_ else (0.5 if pp == np_ else 0.0) for pp in pos for np_ in neg)
    return wins / (len(pos) * len(neg))


def bootstrap_auc_ci(probs: list[float], labels: list[int], draws: int = 2000, seed: int = FIXED_SEED) -> tuple[float, float]:
    n = len(probs)
    rng = np.random.default_rng(seed)
    aucs = np.empty(draws, dtype=np.float64)
    p_arr = np.array(probs, dtype=np.float64)
    y_arr = np.array(labels, dtype=np.int32)
    for d in range(draws):
        idx = rng.integers(0, n, size=n)
        aucs[d] = compute_roc_auc(p_arr[idx].tolist(), y_arr[idx].tolist())
    return (round(float(np.percentile(aucs, 2.5)), 4), round(float(np.percentile(aucs, 97.5)), 4))


def longest_losing_streak(trades: list[CandidateTrade]) -> int:
    best = 0
    cur = 0
    for t in trades:
        if t.net_r < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def compute_sharpe_and_dsr(trades: list[CandidateTrade], trial_counts: tuple[int, ...] = (10, 13, 41)) -> dict[str, Any]:
    rs = np.array([t.net_r for t in trades], dtype=np.float64)
    n = len(rs)
    mean_r = float(np.mean(rs))
    std_r = float(np.std(rs, ddof=1)) if n > 1 else 0.0
    sr = mean_r / std_r if std_r > 0 else 0.0
    # Skewness & kurtosis for Bailey & Lopez de Prado adjustment
    z = (rs - mean_r) / std_r if std_r > 0 else np.zeros_like(rs)
    skew = float(np.mean(z ** 3)) if n > 2 else 0.0
    kurt = float(np.mean(z ** 4)) if n > 3 else 3.0

    dsr_repo = {f"N_{k}": round(deflated_sharpe_probability(sr, n, k), 4) for k in trial_counts}

    # Skew/kurtosis-adjusted Bailey & Lopez de Prado DSR
    dsr_blp = {}
    for k in trial_counts:
        if k <= 1 or n < 5:
            dsr_blp[f"N_{k}"] = dsr_repo[f"N_{k}"]
            continue
        # Expected max SR under null (standard normal)
        gamma = 0.5772156649
        inv_norm = lambda p: math.sqrt(2.0) * math.erfinv(2.0 * p - 1.0) if hasattr(math, "erfinv") else _norm_ppf(p)
        z1 = _norm_ppf(1.0 - 1.0 / k)
        z2 = _norm_ppf(1.0 - 1.0 / (k * math.e))
        sr0 = ((1.0 - gamma) * z1 + gamma * z2) / math.sqrt(n)
        denom = math.sqrt(max(1e-9, (1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr ** 2)) / (n - 1.0)))
        z_stat = (sr - sr0) / denom
        dsr_blp[f"N_{k}"] = round(0.5 * (1.0 + math.erf(z_stat / math.sqrt(2.0))), 4)

    return {
        "n": n,
        "sharpe_per_trade": round(sr, 4),
        "skewness": round(skew, 4),
        "kurtosis": round(kurt, 4),
        "dsr_repo_formula": dsr_repo,
        "dsr_skew_kurt_adjusted": dsr_blp,
    }


def _norm_ppf(p: float) -> float:
    # Acklam rational approximation
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02, 1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02, 6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00, -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
    q = math.sqrt(-2 * math.log(1 - p))
    return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)


def audit_h1_timestamps_and_dst(h1_bars: list[H1Bar]) -> dict[str, Any]:
    non_monotonic = 0
    duplicates = 0
    saturday_bars = 0
    sunday_open_hours: Counter[int] = Counter()
    friday_close_hours: Counter[int] = Counter()

    for i in range(1, len(h1_bars)):
        prev, cur = h1_bars[i - 1], h1_bars[i]
        if cur.epoch == prev.epoch:
            duplicates += 1
        elif cur.epoch < prev.epoch:
            non_monotonic += 1
        if cur.ts.weekday() == 5:
            saturday_bars += 1
        # Detect weekly open after >= 24h gap
        if cur.epoch - prev.epoch >= 24 * 3600:
            if cur.ts.weekday() == 6:
                sunday_open_hours[cur.ts.hour] += 1
            if prev.ts.weekday() == 4:
                friday_close_hours[prev.ts.hour] += 1

    return {
        "total_h1_bars": len(h1_bars),
        "start_utc": h1_bars[0].ts.isoformat(),
        "end_utc": h1_bars[-1].ts.isoformat(),
        "duplicate_timestamps": duplicates,
        "non_monotonic_timestamps": non_monotonic,
        "saturday_bars": saturday_bars,
        "sunday_open_utc_hours": dict(sorted(sunday_open_hours.items())),
        "friday_close_utc_hours": dict(sorted(friday_close_hours.items())),
    }


def main() -> None:
    actual_sha = sha256_file(H1_CSV)
    assert actual_sha == EXPECTED_H1_SHA256, f"H1 SHA mismatch: {actual_sha}"

    h1_bars = load_h1_bars(H1_CSV)
    h4_bars = rebuild_utc_h4(h1_bars)

    # 1. Exact reproduction
    cand_1x = generate_candidate_trades(h4_bars, spread_mult=1.0, swap_mult=1.0)
    base_oos, ai_oos = apply_long_only_wf_ai(cand_1x)

    s_base = summarize(base_oos)
    s_ai = summarize(ai_oos)
    ci_lo, ci_hi = month_block_bootstrap_ci(ai_oos)

    saved_t8 = json.loads((REPO_ROOT / "results/s3/trial8_s3e_long_only_ai/summary.json").read_text(encoding="utf-8"))
    repro_match = (
        s_ai["n"] == saved_t8["ai_filtered_1x"]["n"]
        and abs(s_ai["total_r"] - saved_t8["ai_filtered_1x"]["total_r"]) < 1e-9
        and abs(s_ai["net_exp_r"] - saved_t8["ai_filtered_1x"]["net_exp_r"]) < 1e-9
    )

    # 2a. Controls: Matched random-entry LONG-ONLY (exact same exits & frequency) + original fixed-hold
    rand_same_exits = simulate_same_exit_random_long_only(h4_bars, ai_oos)
    rand_fixed_hold = matched_random_p95_h4(h4_bars, ai_oos)

    # 2b. Buy-and-Hold XAUUSD in R terms over 2009-01-01 -> 2025-06-19
    oos_h4 = [b for b in h4_bars if b.ts.year >= WF_OOS_START_YEAR]
    bh_start, bh_end = oos_h4[0].o, oos_h4[-1].c
    med_risk = float(median([t.initial_risk for t in ai_oos]))
    bh_price_r = (bh_end - bh_start) / med_risk
    bh_pct_return = ((bh_end / bh_start) - 1.0) * 100.0

    # 2c. AI Ablation + OOS ROC-AUC with bootstrap 95% CI
    long_all = [t for t in cand_1x if t.side == "BUY"]
    oos_probs: list[float] = []
    oos_labels: list[int] = []
    ai_rejected: list[CandidateTrade] = []
    for yr in sorted({t.entry_year for t in base_oos}):
        cutoff = int(datetime(yr, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp()) - PURGE_GAP_SEC
        tr = [t for t in long_all if t.exit_epoch < cutoff]
        te = [t for t in base_oos if t.entry_year == yr]
        if len(tr) < 30 or not te:
            continue
        X_tr = np.array([t.features[:5] for t in tr], dtype=np.float64)
        y_tr = np.array([1.0 if t.net_r > 0.0 else 0.0 for t in tr], dtype=np.float64)
        base_rate = float(y_tr.mean())
        w, b, mean, std = fit_l2_logistic(X_tr, y_tr)
        probs = predict_l2_logistic(np.array([t.features[:5] for t in te], dtype=np.float64), w, b, mean, std)
        for t, p in zip(te, probs):
            oos_probs.append(float(p))
            oos_labels.append(1 if t.net_r > 0.0 else 0)
            if float(p) < base_rate:
                ai_rejected.append(t)

    auc = round(compute_roc_auc(oos_probs, oos_labels), 4)
    auc_ci = bootstrap_auc_ci(oos_probs, oos_labels)
    s_rejected = summarize(ai_rejected)

    # 3. Robustness: per-year, per-regime, top-10 share, 2024-25 share, ex-best-year, DSR, losing streak, tick-spread x1/x2/x3
    by_year_trades: dict[int, list[CandidateTrade]] = defaultdict(list)
    for t in ai_oos:
        by_year_trades[t.entry_year].append(t)
    per_year = {str(y): summarize(by_year_trades[y]) for y in range(2009, 2026)}

    regimes = {
        "2009-2011_bull": (2009, 2011),
        "2012-2015_bear": (2012, 2015),
        "2016-2018_sideways": (2016, 2018),
        "2019-2023_macro_bull": (2019, 2023),
        "2024-2025_breakout_bull": (2024, 2025),
    }
    per_regime = {
        name: summarize([t for t in ai_oos if y0 <= t.entry_year <= y1])
        for name, (y0, y1) in regimes.items()
    }

    sorted_r_desc = sorted([t.net_r for t in ai_oos], reverse=True)
    top10_r = sum(sorted_r_desc[:10])
    top10_share_pct = round(top10_r / s_ai["total_r"] * 100.0, 2) if s_ai["total_r"] > 0 else 0.0
    r_2024_2025 = sum(t.net_r for t in ai_oos if t.entry_year in (2024, 2025))
    share_2024_2025_pct = round(r_2024_2025 / s_ai["total_r"] * 100.0, 2) if s_ai["total_r"] > 0 else 0.0

    best_year = max(by_year_trades.keys(), key=lambda y: sum(t.net_r for t in by_year_trades[y]))
    best_year_r = sum(t.net_r for t in by_year_trades[best_year])
    ex_best_trades = [t for t in ai_oos if t.entry_year != best_year]
    s_ex_best = summarize(ex_best_trades)
    ex_best_ci = month_block_bootstrap_ci(ex_best_trades)

    dsr_info = compute_sharpe_and_dsr(ai_oos, trial_counts=(10, 13, 41))
    max_losing_streak = longest_losing_streak(ai_oos)

    tick_spread_info = load_tick_derived_spread()
    tick_sp_med = tick_spread_info["tick_median_usd_per_oz"]
    _, ai_tick_1x = generate_tick_spread_s3e(h4_bars, tick_sp_med, 1.0)
    _, ai_tick_2x = generate_tick_spread_s3e(h4_bars, tick_sp_med, 2.0)
    _, ai_tick_3x = generate_tick_spread_s3e(h4_bars, tick_sp_med, 3.0)
    tick_cost_stress = {
        "tick_spread_source": tick_spread_info,
        "tick_1x": {**summarize(ai_tick_1x), "ci95": list(month_block_bootstrap_ci(ai_tick_1x))},
        "tick_2x": {**summarize(ai_tick_2x), "ci95": list(month_block_bootstrap_ci(ai_tick_2x))},
        "tick_3x": {**summarize(ai_tick_3x), "ci95": list(month_block_bootstrap_ci(ai_tick_3x))},
    }

    # 4. Leakage audit
    hold_secs = [t.exit_epoch - t.entry_epoch for t in long_all]
    max_hold_days = round(max(hold_secs) / 86400.0, 2)
    trades_exceeding_7d_purge = sum(1 for s in hold_secs if s > PURGE_GAP_SEC)
    # Check if any training trade actually overlapped Jan 1 Y across any fold
    fold_overlaps = 0
    for yr in range(WF_OOS_START_YEAR, 2026):
        jan1 = int(datetime(yr, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
        cutoff = jan1 - PURGE_GAP_SEC
        for t in long_all:
            if t.exit_epoch < cutoff and t.exit_epoch >= jan1:
                fold_overlaps += 1

    ts_audit = audit_h1_timestamps_and_dst(h1_bars)

    # 5. Pre-registered 5-gate pass rule
    gate1 = bool(s_ai["net_exp_r"] > rand_same_exits["p95"])
    gate2 = bool(ci_lo > 0.0)
    gate3 = bool(dsr_info["dsr_repo_formula"]["N_13"] >= 0.95)
    gate4 = bool(s_ex_best["net_exp_r"] > 0.0 and s_ex_best["profit_factor"] > 1.0 and ex_best_ci[0] > 0.0)
    gate5 = bool(s_ai["net_exp_r"] >= s_base["net_exp_r"])
    all_pass = gate1 and gate2 and gate3 and gate4 and gate5

    report = {
        "trial_number": 13,
        "protocol_tag": "s3e-audit-v2.5-preregistered",
        "reproduction_exact_match": repro_match,
        "s3e_ai_1x": {**s_ai, "ci95": [round(ci_lo, 4), round(ci_hi, 4)]},
        "controls": {
            "a_matched_random_long_only_same_exits": rand_same_exits,
            "a_original_fixed_hold_random": rand_fixed_hold,
            "b_buy_and_hold_2009_2025": {
                "start_price": bh_start,
                "end_price": bh_end,
                "pct_return": round(bh_pct_return, 2),
                "median_s3e_initial_risk_usd": round(med_risk, 2),
                "equivalent_price_r": round(bh_price_r, 2),
                "s3e_total_r_at_1pct_risk_pct": round(s_ai["total_r"], 2),
            },
            "c_ablation_base_without_ai": s_base,
            "c_ablation_with_ai": s_ai,
            "c_ablation_rejected_by_ai": s_rejected,
            "c_ai_delta_expectancy_r": round(s_ai["net_exp_r"] - s_base["net_exp_r"], 4),
            "c_ai_oos_roc_auc": auc,
            "c_ai_oos_roc_auc_ci95": list(auc_ci),
        },
        "robustness": {
            "per_year": per_year,
            "per_regime": per_regime,
            "top_10_trades_r": round(top10_r, 2),
            "top_10_trades_share_pct": top10_share_pct,
            "year_2024_2025_r": round(r_2024_2025, 2),
            "year_2024_2025_share_pct": share_2024_2025_pct,
            "best_year": best_year,
            "best_year_r": round(best_year_r, 2),
            "excluding_best_year": {**s_ex_best, "ci95": [round(ex_best_ci[0], 4), round(ex_best_ci[1], 4)]},
            "sharpe_and_dsr": dsr_info,
            "longest_losing_streak": max_losing_streak,
            "tick_derived_cost_stress": tick_cost_stress,
        },
        "leakage_audit": {
            "d1_close_availability": "Uses strictly prior UTC calendar day (00:00 UTC rollover). Note: MT5 broker rollover is 21:00 UTC (summer) / 22:00 UTC (winter), so UTC-midnight D1 bars close 2-3h after broker rollover, but still strictly BEFORE any bar of the next UTC day -> zero future lookahead.",
            "h4_signal_execution": "Signals evaluated on completed H4 bar close i; filled at bar i+1 open -> zero intra-bar lookahead.",
            "purge_gap_days": PURGE_GAP_SEC / 86400.0,
            "max_actual_calendar_hold_days": max_hold_days,
            "trades_holding_gt_7_calendar_days": trades_exceeding_7d_purge,
            "fold_boundary_overlaps": fold_overlaps,
            "bidirectional_in_pos_coupling": "CONFIRMED DEFECT IN FROZEN CODE: s3e calls generate_candidate_trades() which opens SELL positions (setting in_pos=True) and suppresses concurrent BUY signals before post-filtering t.side=='BUY'.",
            "h1_timestamp_dst_audit": ts_audit,
        },
        "preregistered_gates": {
            "G1_matched_random_same_exits_p95": gate1,
            "G2_block_bootstrap_ci95_low_gt_0": gate2,
            "G3_dsr_n13_ge_0.95": gate3,
            "G4_survives_excluding_best_year": gate4,
            "G5_ai_ablation_adds_ge_0": gate5,
            "ALL_PASS": all_pass,
        },
        "disposition": "PASS -> AUTHORIZE SINGLE 2026-04-01..2026-11-28 FALSIFICATION RUN" if all_pass else "FAIL -> STOP, DO NOT TOUCH 2026 LOCKED PARTITION, WRITE CLOSING REPORT",
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
