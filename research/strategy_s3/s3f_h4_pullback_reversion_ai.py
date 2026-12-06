"""Stage S3 — Trial #9 of 41: S3-F (H4 Pullback Mean-Reversion + Purged Walk-Forward AI Meta-Labeler).

Complementary Engine to S3-E (Breakout):
  - While S3-E buys breakouts above Donchian(20) high, S3-F buys oversold H4 pullbacks into support
    when D1 macro structure is intact (prior D1 close > D1 EMA50).
  - Entry Trigger (causal on H4 bar close -> fills next H4 open, avoiding 20:00 UTC rollover):
      1) Prior completed D1 close > D1 EMA(50) (no catching knives in multi-year gold crashes).
      2) H4 RSI(14) < 38.0 and H4 close < H4 EMA(20) - 1.0 * ATR_H4(14).
      3) Buyer rejection confirmation: (close - low) / max(high - low, 1e-6) >= 0.35.
  - Risk & Exit:
      - SL = 2.0 * ATR_H4(14) (clamped [1.50, 120.00]).
      - TP = 2.0R fixed target (SL-first tie-breaking, gap-through-stop fills).
      - Max hold cap = 24 H4 bars (4 trading days) to keep overnight swap minimal.
  - AI Meta-Labeler: L2-regularized Logistic Regression on 5 stationary features, trained strictly via
    Purged Expanding Walk-Forward (exit_epoch < Jan 1 Y - 7-day purge gap), cutoff = causal train base rate.
  - Strict Anti-Bull-Drift Control: must beat 95th percentile of 200 matched LONG-ONLY random BUY draws.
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
    COMMISSION_PER_OZ_RT,
    EXPECTED_H1_SHA256,
    H1_CSV,
    H1Bar,
    era_spread_price,
    load_h1_bars,
    sha256_file,
)
from research.strategy_s3.s3d_h4_ai_metalabel import (
    ATR_PERIOD,
    PRIMARY_START_EPOCH,
    PURGE_GAP_SEC,
    WF_OOS_START_YEAR,
    CandidateTrade,
    count_rollover_nights,
    era_annual_swap_rate,
    fit_l2_logistic,
    matched_random_p95_h4,
    month_block_bootstrap_ci,
    predict_l2_logistic,
    rebuild_utc_h4,
    summarize,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "results" / "s3" / "trial9_s3f_h4_pullback_ai"

# Frozen S3-F parameters
H4_EMA_PERIOD = 20
D1_EMA_PERIOD = 50
RSI_OVERSOLD_MAX = 38.0
DIP_ATR_MULT = 1.0
MIN_CLOSE_OFF_LOW = 0.35
SL_ATR_MULT = 2.0
TP_R_MULT = 2.0
MAX_HOLD_H4_BARS = 24
MIN_STOP_PRICE = 1.50
MAX_STOP_PRICE = 120.00


def compute_s3f_indicators(h4_bars: list[H1Bar]) -> dict[str, object]:
    n = len(h4_bars)
    atr_h4: list[float | None] = [None] * n
    atr_ma50: list[float | None] = [None] * n
    ema20_h4: list[float | None] = [None] * n
    rsi_h4: list[float | None] = [None] * n

    # Wilder ATR(14) + MA50(ATR)
    trs: list[float] = []
    prev_atr: float | None = None
    atr_hist: list[float] = []
    for i, b in enumerate(h4_bars):
        tr = (b.h - b.l) if i == 0 else max(b.h - b.l, abs(b.h - h4_bars[i - 1].c), abs(b.l - h4_bars[i - 1].c))
        trs.append(tr)
        if i == ATR_PERIOD - 1:
            prev_atr = sum(trs) / ATR_PERIOD
            atr_h4[i] = prev_atr
        elif i >= ATR_PERIOD and prev_atr is not None:
            prev_atr = (prev_atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD
            atr_h4[i] = prev_atr
        if atr_h4[i] is not None:
            atr_hist.append(atr_h4[i])  # type: ignore[arg-type]
            if len(atr_hist) >= 50:
                atr_ma50[i] = sum(atr_hist[-50:]) / 50.0

    # H4 EMA(20)
    k20 = 2.0 / (H4_EMA_PERIOD + 1.0)
    prev_e20: float | None = None
    for i, b in enumerate(h4_bars):
        if i == H4_EMA_PERIOD - 1:
            prev_e20 = sum(x.c for x in h4_bars[:H4_EMA_PERIOD]) / H4_EMA_PERIOD
            ema20_h4[i] = prev_e20
        elif i >= H4_EMA_PERIOD and prev_e20 is not None:
            prev_e20 = b.c * k20 + prev_e20 * (1.0 - k20)
            ema20_h4[i] = prev_e20

    # Wilder RSI(14)
    gains: list[float] = []
    losses: list[float] = []
    avg_g = 0.0
    avg_l = 0.0
    for i in range(1, n):
        diff = h4_bars[i].c - h4_bars[i - 1].c
        g = max(diff, 0.0)
        l = max(-diff, 0.0)
        gains.append(g)
        losses.append(l)
        if i == ATR_PERIOD:
            avg_g = sum(gains) / ATR_PERIOD
            avg_l = sum(losses) / ATR_PERIOD
            rs = avg_g / avg_l if avg_l > 0 else 100.0
            rsi_h4[i] = 100.0 - (100.0 / (1.0 + rs))
        elif i > ATR_PERIOD:
            avg_g = (avg_g * (ATR_PERIOD - 1) + g) / ATR_PERIOD
            avg_l = (avg_l * (ATR_PERIOD - 1) + l) / ATR_PERIOD
            rs = avg_g / avg_l if avg_l > 0 else 100.0
            rsi_h4[i] = 100.0 - (100.0 / (1.0 + rs))

    # Prior completed D1 close, D1 EMA(50), D1 ATR(14)
    by_day: dict[tuple[int, int, int], list[H1Bar]] = defaultdict(list)
    for b in h4_bars:
        by_day[(b.ts.year, b.ts.month, b.ts.day)].append(b)
    days_sorted = sorted(by_day.keys())

    prior_d1: dict[tuple[int, int, int], tuple[float, float, float]] = {}
    d_closes: list[float] = []
    d_trs: list[float] = []
    d_ema50: float | None = None
    d_atr14: float | None = None
    d_prev_c: float | None = None
    k50 = 2.0 / (D1_EMA_PERIOD + 1.0)

    for day in days_sorted:
        if d_prev_c is not None and d_ema50 is not None and d_atr14 is not None:
            prior_d1[day] = (d_prev_c, d_ema50, d_atr14)
        grp = by_day[day]
        dh = max(x.h for x in grp)
        dl = min(x.l for x in grp)
        dc = grp[-1].c
        tr = (dh - dl) if d_prev_c is None else max(dh - dl, abs(dh - d_prev_c), abs(dl - d_prev_c))
        d_prev_c = dc
        d_closes.append(dc)
        d_trs.append(tr)
        if len(d_closes) == D1_EMA_PERIOD:
            d_ema50 = sum(d_closes) / D1_EMA_PERIOD
        elif len(d_closes) > D1_EMA_PERIOD and d_ema50 is not None:
            d_ema50 = dc * k50 + d_ema50 * (1.0 - k50)
        if len(d_trs) == ATR_PERIOD:
            d_atr14 = sum(d_trs) / ATR_PERIOD
        elif len(d_trs) > ATR_PERIOD and d_atr14 is not None:
            d_atr14 = (d_atr14 * (ATR_PERIOD - 1) + tr) / ATR_PERIOD

    return {
        "atr_h4": atr_h4,
        "atr_ma50": atr_ma50,
        "ema20_h4": ema20_h4,
        "rsi_h4": rsi_h4,
        "prior_d1": prior_d1,
    }


def generate_s3f_candidates(
    h4_bars: list[H1Bar],
    *,
    spread_mult: float = 1.0,
    swap_mult: float = 1.0,
) -> list[CandidateTrade]:
    ind = compute_s3f_indicators(h4_bars)
    atr_h4: list[float | None] = ind["atr_h4"]  # type: ignore[assignment]
    atr_ma50: list[float | None] = ind["atr_ma50"]  # type: ignore[assignment]
    ema20_h4: list[float | None] = ind["ema20_h4"]  # type: ignore[assignment]
    rsi_h4: list[float | None] = ind["rsi_h4"]  # type: ignore[assignment]
    prior_d1: dict[tuple[int, int, int], tuple[float, float, float]] = ind["prior_d1"]  # type: ignore[assignment]

    trades: list[CandidateTrade] = []
    in_pos = False
    pos_entry_idx = -1
    pos_entry_epoch = 0
    pos_entry_year = 0
    pos_entry_month = 0
    pos_entry_fill = 0.0
    pos_sl = 0.0
    pos_tp = 0.0
    pos_risk = 0.0
    pos_feats: tuple[float, float, float, float, float, float] = (0.0,) * 6

    pending: tuple[float, tuple[float, float, float, float, float, float]] | None = None

    for i, b in enumerate(h4_bars):
        sp = era_spread_price(b.ts.year, spread_mult=spread_mult)

        # 1) Fill pending BUY at bar i open (avoid 20:00 UTC rollover)
        if pending is not None and not in_pos:
            sig_atr, sig_feats = pending
            pending = None
            if b.ts.hour != 20:
                risk = min(max(SL_ATR_MULT * sig_atr, MIN_STOP_PRICE), MAX_STOP_PRICE)
                fill = b.o + sp  # Buy at Ask
                in_pos = True
                pos_entry_idx = i
                pos_entry_epoch = b.epoch
                pos_entry_year = b.ts.year
                pos_entry_month = b.ts.month
                pos_entry_fill = fill
                pos_sl = fill - risk
                pos_tp = fill + TP_R_MULT * risk
                pos_risk = risk
                pos_feats = sig_feats

        # 2) Manage open LONG position (SL-first tie-breaking)
        if in_pos:
            bars_held = i - pos_entry_idx
            exit_fill: float | None = None
            exit_reason = ""

            if bars_held >= MAX_HOLD_H4_BARS:
                exit_fill = b.o
                exit_reason = "time_cap"
            elif b.o <= pos_sl:
                exit_fill = b.o
                exit_reason = "sl_gap"
            elif b.l <= pos_sl:
                exit_fill = pos_sl
                exit_reason = "sl"
            elif b.h >= pos_tp:
                exit_fill = pos_tp
                exit_reason = "tp"

            if exit_fill is not None:
                pnl = exit_fill - pos_entry_fill
                gross_r = pnl / pos_risk
                comm_r = COMMISSION_PER_OZ_RT / pos_risk
                nights = count_rollover_nights(pos_entry_epoch, b.epoch)
                swap_rate = era_annual_swap_rate(pos_entry_year, swap_mult=swap_mult)
                swap_cost = pos_entry_fill * (swap_rate / 365.0) * nights
                swap_r = swap_cost / pos_risk
                net_r = gross_r - comm_r - swap_r

                if pos_entry_epoch >= PRIMARY_START_EPOCH:
                    trades.append(
                        CandidateTrade(
                            trade_id=len(trades) + 1,
                            side="BUY",
                            entry_epoch=pos_entry_epoch,
                            exit_epoch=b.epoch,
                            entry_year=pos_entry_year,
                            entry_month=pos_entry_month,
                            bars_held=max(1, bars_held),
                            entry_fill=pos_entry_fill,
                            exit_fill=exit_fill,
                            initial_risk=pos_risk,
                            gross_r=gross_r,
                            comm_r=comm_r,
                            swap_r=swap_r,
                            net_r=net_r,
                            exit_reason=exit_reason,
                            features=pos_feats,
                        )
                    )
                in_pos = False

        # 3) Evaluate new oversold pullback trigger on bar i close
        if not in_pos and pending is None and b.epoch >= PRIMARY_START_EPOCH:
            a = atr_h4[i]
            am = atr_ma50[i]
            e20 = ema20_h4[i]
            r = rsi_h4[i]
            dctx = prior_d1.get((b.ts.year, b.ts.month, b.ts.day))
            if a is None or am is None or e20 is None or r is None or dctx is None:
                continue
            if a <= 0 or am <= 0 or dctx[2] <= 0:
                continue

            d_close, d_ema50, d_atr14 = dctx
            bar_range = max(b.h - b.l, 1e-6)
            close_off_low = (b.c - b.l) / bar_range

            if (
                d_close > d_ema50
                and r < RSI_OVERSOLD_MAX
                and b.c < (e20 - DIP_ATR_MULT * a)
                and close_off_low >= MIN_CLOSE_OFF_LOW
            ):
                dip_depth = (e20 - b.c) / a
                rsi_os = (50.0 - r) / 50.0
                atr_ratio = a / am
                d_trend_z = (d_close - d_ema50) / d_atr14
                feats = (dip_depth, rsi_os, atr_ratio, d_trend_z, close_off_low, 1.0)
                pending = (a, feats)

    return trades


def apply_s3f_wf_ai(
    all_trades: list[CandidateTrade],
    *,
    oos_start_year: int = WF_OOS_START_YEAR,
) -> tuple[list[CandidateTrade], list[CandidateTrade]]:
    oos_unfiltered = [t for t in all_trades if t.entry_year >= oos_start_year]
    ai_selected: list[CandidateTrade] = []

    years = sorted({t.entry_year for t in oos_unfiltered})
    for yr in years:
        cutoff_epoch = int(datetime(yr, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp()) - PURGE_GAP_SEC
        train_set = [t for t in all_trades if t.exit_epoch < cutoff_epoch]
        test_set = [t for t in oos_unfiltered if t.entry_year == yr]
        if len(train_set) < 25 or not test_set:
            continue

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


def run_trial9() -> dict:
    actual_sha = sha256_file(H1_CSV)
    if actual_sha != EXPECTED_H1_SHA256:
        raise RuntimeError(f"H1 CSV SHA-256 mismatch: {actual_sha}")

    h1_bars = load_h1_bars(H1_CSV)
    h4_bars = rebuild_utc_h4(h1_bars)

    cand_1x = generate_s3f_candidates(h4_bars, spread_mult=1.0, swap_mult=1.0)
    cand_2x = generate_s3f_candidates(h4_bars, spread_mult=2.0, swap_mult=2.0)

    base_oos_1x, ai_oos_1x = apply_s3f_wf_ai(cand_1x)
    _, ai_oos_2x = apply_s3f_wf_ai(cand_2x)

    s_base = summarize(base_oos_1x)
    s_ai_1x = summarize(ai_oos_1x)
    s_ai_2x = summarize(ai_oos_2x)
    ci_low, ci_high = month_block_bootstrap_ci(ai_oos_1x)
    ci2_low, ci2_high = month_block_bootstrap_ci(ai_oos_2x)
    rand_ctrl = matched_random_p95_h4(h4_bars, ai_oos_1x)

    by_year: dict[int, float] = defaultdict(float)
    for t in ai_oos_1x:
        by_year[t.entry_year] += t.net_r
    full_years = list(range(2009, 2025))
    pos_years = sum(1 for y in full_years if by_year[y] > 0)

    gates = {
        "G1_min_trades_200": s_ai_1x["n"] >= 200,
        "G2_net_exp_gt_0.10R": s_ai_1x["net_exp_r"] > 0.10,
        "G3_ci95_low_gt_0": ci_low > 0.0,
        "G4_beats_long_only_random_p95": s_ai_1x["net_exp_r"] > rand_ctrl["p95"],
        "G5_2x_cost_stress_positive": s_ai_2x["net_exp_r"] > 0.0,
        "G6_pos_years_ge_60pct": pos_years >= math.ceil(0.60 * len(full_years)),
    }
    verdict = "PASS_PRIMARY_CANDIDATE" if all(gates.values()) else ("INCONCLUSIVE" if ci_low <= 0.0 <= ci_high else "FAIL_PRIMARY")

    summary = {
        "trial_number": 9,
        "strategy_id": "s3_f_h4_pullback_reversion_ai",
        "protocol": "v2.4",
        "h1_csv_sha256": actual_sha,
        "window": "WF OOS 2009-01-01 -> 2025-06-19 (2005-2008 warmup; Validation & OOS locked)",
        "base_unfiltered_oos": s_base,
        "ai_filtered_1x": {**s_ai_1x, "ci95": [ci_low, ci_high], "r_per_year": s_ai_1x["total_r"] / 16.47},
        "ai_filtered_2x_cost": {**s_ai_2x, "ci95": [ci2_low, ci2_high]},
        "matched_long_only_random_200": rand_ctrl,
        "positive_full_years": f"{pos_years}/{len(full_years)}",
        "gates": gates,
        "verdict": verdict,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_trial9(), indent=2))
