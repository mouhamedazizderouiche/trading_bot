"""Stage S3 — Trial #6 of 41: S3-D (H4/D1 Breakout + Purged Walk-Forward AI Meta-Labeler).

Team Leader Decision (Protocol v2.1):
  - Why H4/D1: spread + commission is < 0.015R per trade (vs ~0.125R on H1).
  - Why max hold cap (30 H4 bars = 5 trading days): cuts multi-week overnight swap drag.
  - Why AI Meta-Labeler: instead of predicting raw price, a strictly causal L2-regularized
    Logistic Regression is trained via Purged Expanding Walk-Forward (for each test year Y in
    2009..2025, trained ONLY on trades whose exit_epoch < Jan 1 Y minus 7-day purge gap) to
    predict P(trade net_r > 0) from 6 stationary microstructure/regime features.
  - Data: Verified UTC MetaQuotes-Demo H1 rebuilt causally into UTC H4 & D1 (2005-01-01 -> 2025-06-19).
  - ZERO Validation (2026-04-01+) or OOS (2026-08-01+) contact.
  - Full J4 Bid-only cost model (era spread + $7/lot RT commission + overnight swap w/ Wed 3x),
    2x cost stress, 200-draw matched random-entry control, 2000-draw month-block bootstrap CI.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random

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

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "results" / "s3" / "trial6_s3d_h4_ai_metalabel"

PRIMARY_START_EPOCH = int(datetime(2005, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
WF_OOS_START_YEAR = 2009  # 2005..2008 initial training warmup; 2009..2025 strict WF OOS
PURGE_GAP_SEC = 7 * 86400

# Frozen S3-D parameters
DONCHIAN_L = 20
D1_EMA_PERIOD = 20
ATR_PERIOD = 14
ATR_MULT = 2.0
MAX_HOLD_H4_BARS = 30  # 5 trading days cap to limit swap drag
MIN_STOP_PRICE = 1.50
MAX_STOP_PRICE = 120.00
AI_PROB_THRESHOLD = 0.50
AI_L2_LAMBDA = 2.0
BOOTSTRAP_DRAWS = 2000
RANDOM_DRAWS = 200
FIXED_SEED = 20261206


@dataclass(frozen=True)
class CandidateTrade:
    trade_id: int
    side: str
    entry_epoch: int
    exit_epoch: int
    entry_year: int
    entry_month: int
    bars_held: int
    entry_fill: float
    exit_fill: float
    initial_risk: float
    gross_r: float
    comm_r: float
    swap_r: float
    net_r: float
    exit_reason: str
    features: tuple[float, float, float, float, float, float]


def era_annual_swap_rate(year: int, swap_mult: float = 1.0) -> float:
    """Annualized overnight financing rate (same J4 era schedule as S2)."""
    if year <= 2011:
        base = 0.030
    elif year <= 2018:
        base = 0.025
    else:
        base = 0.045
    return base * swap_mult


def count_rollover_nights(entry_epoch: int, exit_epoch: int) -> int:
    """Count UTC 21:00 rollovers crossed (Wednesday counts as 3x swap)."""
    if exit_epoch <= entry_epoch:
        return 0
    dt_start = datetime.fromtimestamp(entry_epoch, tz=timezone.utc)
    dt_end = datetime.fromtimestamp(exit_epoch, tz=timezone.utc)
    cur_day = datetime(dt_start.year, dt_start.month, dt_start.day, 21, 0, tzinfo=timezone.utc)
    if cur_day.timestamp() <= entry_epoch:
        cur_day = datetime.fromtimestamp(cur_day.timestamp() + 86400, tz=timezone.utc)
    nights = 0
    while cur_day.timestamp() <= exit_epoch:
        wd = cur_day.weekday()
        if wd < 5:  # Mon..Fri
            nights += 3 if wd == 2 else 1  # Triple swap Wednesday
        cur_day = datetime.fromtimestamp(cur_day.timestamp() + 86400, tz=timezone.utc)
    return nights


def rebuild_utc_h4(h1_bars: list[H1Bar]) -> list[H1Bar]:
    """Causally aggregate UTC H1 bars into 4-hour UTC buckets (00, 04, 08, 12, 16, 20)."""
    buckets: dict[int, list[H1Bar]] = defaultdict(list)
    for b in h1_bars:
        b_epoch = (b.epoch // 14400) * 14400
        buckets[b_epoch].append(b)
    out: list[H1Bar] = []
    for ep in sorted(buckets.keys()):
        grp = buckets[ep]
        out.append(
            H1Bar(
                epoch=ep,
                ts=datetime.fromtimestamp(ep, tz=timezone.utc),
                o=grp[0].o,
                h=max(x.h for x in grp),
                l=min(x.l for x in grp),
                c=grp[-1].c,
            )
        )
    return out


def compute_h4_d1_features(h4_bars: list[H1Bar]) -> dict[str, object]:
    """Compute strictly causal H4 ATR(14), MA50(ATR), RSI(14), Donchian(20), and prior-day D1 EMA20/ATR14."""
    n = len(h4_bars)
    atr_h4: list[float | None] = [None] * n
    atr_ma50: list[float | None] = [None] * n
    rsi_h4: list[float | None] = [None] * n
    don_high: list[float | None] = [None] * n
    don_low: list[float | None] = [None] * n

    # Wilder ATR(14) on H4
    trs: list[float] = []
    prev_atr: float | None = None
    atr_vals: list[float] = []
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
            atr_vals.append(atr_h4[i])  # type: ignore[arg-type]
            if len(atr_vals) >= 50:
                atr_ma50[i] = sum(atr_vals[-50:]) / 50.0

    # Wilder RSI(14) on H4 closes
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

    # Causal Donchian(20) from strictly prior bars [i - L .. i - 1]
    for i in range(DONCHIAN_L, n):
        window = h4_bars[i - DONCHIAN_L : i]
        don_high[i] = max(x.h for x in window)
        don_low[i] = min(x.l for x in window)

    # Prior completed D1 EMA(20), D1 ATR(14), D1 close
    by_day: dict[tuple[int, int, int], list[H1Bar]] = defaultdict(list)
    for b in h4_bars:
        by_day[(b.ts.year, b.ts.month, b.ts.day)].append(b)
    days_sorted = sorted(by_day.keys())

    prior_d1_ctx: dict[tuple[int, int, int], tuple[float, float, float]] = {}  # (d_close, d_ema20, d_atr14)
    d_closes: list[float] = []
    d_trs: list[float] = []
    d_ema: float | None = None
    d_atr: float | None = None
    d_prev_c: float | None = None
    k = 2.0 / (D1_EMA_PERIOD + 1.0)

    for day in days_sorted:
        if d_prev_c is not None and d_ema is not None and d_atr is not None:
            prior_d1_ctx[day] = (d_prev_c, d_ema, d_atr)
        grp = by_day[day]
        dh = max(x.h for x in grp)
        dl = min(x.l for x in grp)
        dc = grp[-1].c
        tr = (dh - dl) if d_prev_c is None else max(dh - dl, abs(dh - d_prev_c), abs(dl - d_prev_c))
        d_prev_c = dc
        d_closes.append(dc)
        d_trs.append(tr)
        if len(d_closes) == D1_EMA_PERIOD:
            d_ema = sum(d_closes) / D1_EMA_PERIOD
        elif len(d_closes) > D1_EMA_PERIOD and d_ema is not None:
            d_ema = dc * k + d_ema * (1.0 - k)
        if len(d_trs) == ATR_PERIOD:
            d_atr = sum(d_trs) / ATR_PERIOD
        elif len(d_trs) > ATR_PERIOD and d_atr is not None:
            d_atr = (d_atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD

    return {
        "atr_h4": atr_h4,
        "atr_ma50": atr_ma50,
        "rsi_h4": rsi_h4,
        "don_high": don_high,
        "don_low": don_low,
        "prior_d1_ctx": prior_d1_ctx,
    }


def generate_candidate_trades(
    h4_bars: list[H1Bar],
    *,
    spread_mult: float = 1.0,
    swap_mult: float = 1.0,
) -> list[CandidateTrade]:
    """Generate all base H4/D1 breakout candidate trades with causal features attached."""
    ind = compute_h4_d1_features(h4_bars)
    atr_h4: list[float | None] = ind["atr_h4"]  # type: ignore[assignment]
    atr_ma50: list[float | None] = ind["atr_ma50"]  # type: ignore[assignment]
    rsi_h4: list[float | None] = ind["rsi_h4"]  # type: ignore[assignment]
    don_high: list[float | None] = ind["don_high"]  # type: ignore[assignment]
    don_low: list[float | None] = ind["don_low"]  # type: ignore[assignment]
    prior_d1_ctx: dict[tuple[int, int, int], tuple[float, float, float]] = ind["prior_d1_ctx"]  # type: ignore[assignment]

    trades: list[CandidateTrade] = []
    in_pos = False
    pos_side = ""
    pos_entry_idx = -1
    pos_entry_epoch = 0
    pos_entry_year = 0
    pos_entry_month = 0
    pos_entry_fill = 0.0
    pos_sl = 0.0
    pos_risk = 0.0
    pos_best = 0.0
    pos_feats: tuple[float, float, float, float, float, float] = (0.0,) * 6

    pending: tuple[str, float, tuple[float, float, float, float, float, float]] | None = None

    for i, b in enumerate(h4_bars):
        sp = era_spread_price(b.ts.year, spread_mult=spread_mult)

        # 1) Fill pending signal at bar i open (avoid 20:00 UTC rollover bar open)
        if pending is not None and not in_pos:
            sig_side, sig_atr, sig_feats = pending
            pending = None
            if b.ts.hour != 20:
                risk = min(max(ATR_MULT * sig_atr, MIN_STOP_PRICE), MAX_STOP_PRICE)
                fill = (b.o + sp) if sig_side == "BUY" else b.o
                sl = (fill - risk) if sig_side == "BUY" else (fill + risk)
                in_pos = True
                pos_side = sig_side
                pos_entry_idx = i
                pos_entry_epoch = b.epoch
                pos_entry_year = b.ts.year
                pos_entry_month = b.ts.month
                pos_entry_fill = fill
                pos_sl = sl
                pos_risk = risk
                pos_best = b.h if sig_side == "BUY" else (b.l + sp)
                pos_feats = sig_feats

        # 2) Manage open position on bar i
        if in_pos:
            bars_held = i - pos_entry_idx
            exit_fill: float | None = None
            exit_reason = ""

            if bars_held >= MAX_HOLD_H4_BARS:
                exit_fill = b.o if pos_side == "BUY" else (b.o + sp)
                exit_reason = "time_cap"
            elif pos_side == "BUY":
                if b.o <= pos_sl:
                    exit_fill = b.o
                    exit_reason = "sl_gap"
                elif b.l <= pos_sl:
                    exit_fill = pos_sl
                    exit_reason = "sl_trail"
                else:
                    if b.h > pos_best:
                        pos_best = b.h
                    cur_atr = atr_h4[i]
                    if cur_atr is not None:
                        cand_sl = pos_best - ATR_MULT * cur_atr
                        if cand_sl > pos_sl:
                            pos_sl = cand_sl
            else:
                ask_o = b.o + sp
                ask_h = b.h + sp
                ask_l = b.l + sp
                if ask_o >= pos_sl:
                    exit_fill = ask_o
                    exit_reason = "sl_gap"
                elif ask_h >= pos_sl:
                    exit_fill = pos_sl
                    exit_reason = "sl_trail"
                else:
                    if ask_l < pos_best:
                        pos_best = ask_l
                    cur_atr = atr_h4[i]
                    if cur_atr is not None:
                        cand_sl = pos_best + ATR_MULT * cur_atr
                        if cand_sl < pos_sl:
                            pos_sl = cand_sl

            if exit_fill is not None:
                pnl = (exit_fill - pos_entry_fill) if pos_side == "BUY" else (pos_entry_fill - exit_fill)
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
                            side=pos_side,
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

        # 3) Check new breakout signal on bar i close
        if not in_pos and pending is None and b.epoch >= PRIMARY_START_EPOCH:
            a = atr_h4[i]
            am = atr_ma50[i]
            r = rsi_h4[i]
            dh = don_high[i]
            dl = don_low[i]
            dctx = prior_d1_ctx.get((b.ts.year, b.ts.month, b.ts.day))
            if a is None or am is None or r is None or dh is None or dl is None or dctx is None:
                continue
            if a <= 0 or am <= 0 or dctx[2] <= 0:
                continue

            d_close, d_ema20, d_atr14 = dctx
            d_trend_z = (d_close - d_ema20) / d_atr14
            atr_ratio = a / am
            body_ratio = abs(b.c - b.o) / max(b.h - b.l, 1e-6)
            rsi_norm = (r - 50.0) / 50.0

            if b.c > dh and d_close > d_ema20:
                brk_str = (b.c - dh) / a
                feats = (brk_str, atr_ratio, d_trend_z, rsi_norm, body_ratio, 1.0)
                pending = ("BUY", a, feats)
            elif b.c < dl and d_close < d_ema20:
                brk_str = (dl - b.c) / a
                feats = (brk_str, atr_ratio, -d_trend_z, -rsi_norm, body_ratio, -1.0)
                pending = ("SELL", a, feats)

    return trades


def fit_l2_logistic(X: np.ndarray, y: np.ndarray, l2: float = AI_L2_LAMBDA, steps: int = 250, lr: float = 0.15) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """Fit standardized L2-regularized logistic regression in pure NumPy (deterministic)."""
    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std = np.where(std < 1e-8, 1.0, std)
    Xs = (X - mean) / std
    n, d = Xs.shape
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    for _ in range(steps):
        z = np.clip(Xs @ w + b, -30.0, 30.0)
        p = 1.0 / (1.0 + np.exp(-z))
        err = p - y
        grad_w = (Xs.T @ err) / n + (l2 / n) * w
        grad_b = float(err.mean())
        w -= lr * grad_w
        b -= lr * grad_b
    return w, b, mean, std


def predict_l2_logistic(X: np.ndarray, w: np.ndarray, b: float, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    Xs = (X - mean) / std
    z = np.clip(Xs @ w + b, -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-z))


def apply_purged_walkforward_meta_labeler(
    trades: list[CandidateTrade],
    *,
    oos_start_year: int = WF_OOS_START_YEAR,
    prob_threshold: float = AI_PROB_THRESHOLD,
) -> tuple[list[CandidateTrade], list[CandidateTrade]]:
    """Strictly causal expanding Walk-Forward AI filter with 7-day purge gap.

    Returns (all_oos_unfiltered_trades, ai_filtered_oos_trades).
    """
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
        w, b, mean, std = fit_l2_logistic(X_tr, y_tr)

        X_te = np.array([t.features for t in test_set], dtype=np.float64)
        probs = predict_l2_logistic(X_te, w, b, mean, std)
        for t, prob in zip(test_set, probs):
            if float(prob) >= prob_threshold:
                ai_selected.append(t)

    return oos_unfiltered, ai_selected


def month_block_bootstrap_ci(trades: list[CandidateTrade], draws: int = BOOTSTRAP_DRAWS, seed: int = FIXED_SEED) -> tuple[float, float]:
    if not trades:
        return (0.0, 0.0)
    by_month: dict[tuple[int, int], list[float]] = defaultdict(list)
    for t in trades:
        by_month[(t.entry_year, t.entry_month)].append(t.net_r)
    blocks = list(by_month.values())
    m = len(blocks)
    rng = np.random.default_rng(seed)
    means = np.empty(draws, dtype=np.float64)
    for d in range(draws):
        idx = rng.integers(0, m, size=m)
        s = 0.0
        cnt = 0
        for j in idx:
            blk = blocks[int(j)]
            s += sum(blk)
            cnt += len(blk)
        means[d] = s / cnt if cnt > 0 else 0.0
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))


def matched_random_p95_h4(
    h4_bars: list[H1Bar],
    trades: list[CandidateTrade],
    *,
    draws: int = RANDOM_DRAWS,
    seed: int = FIXED_SEED + 1,
) -> dict[str, float]:
    by_year_idx: dict[int, list[int]] = defaultdict(list)
    for idx, b in enumerate(h4_bars):
        if b.ts.year >= WF_OOS_START_YEAR and b.ts.hour != 20:
            by_year_idx[b.ts.year].append(idx)

    rng = random.Random(seed)
    n_bars = len(h4_bars)
    draw_means: list[float] = []
    for _ in range(draws):
        tot = 0.0
        cnt = 0
        for t in trades:
            pool = by_year_idx.get(t.entry_year)
            if not pool:
                continue
            ei = rng.choice(pool)
            xi = min(n_bars - 1, ei + t.bars_held)
            eb = h4_bars[ei]
            xb = h4_bars[xi]
            sp = era_spread_price(eb.ts.year, spread_mult=1.0)
            if t.side == "BUY":
                efill = eb.o + sp
                pnl = xb.o - efill
            else:
                efill = eb.o
                pnl = efill - (xb.o + sp)
            nights = count_rollover_nights(eb.epoch, xb.epoch)
            swap_cost = efill * (era_annual_swap_rate(eb.ts.year, 1.0) / 365.0) * nights
            net_r = (pnl - COMMISSION_PER_OZ_RT - swap_cost) / t.initial_risk
            tot += net_r
            cnt += 1
        draw_means.append(tot / cnt if cnt > 0 else 0.0)
    arr = np.array(draw_means, dtype=np.float64)
    return {
        "mean": float(np.mean(arr)),
        "p50": float(np.percentile(arr, 50)),
        "p95": float(np.percentile(arr, 95)),
    }


def summarize(trades: list[CandidateTrade]) -> dict[str, float | int]:
    n = len(trades)
    if n == 0:
        return {"n": 0, "net_exp_r": 0.0, "total_r": 0.0, "win_rate": 0.0, "profit_factor": 0.0, "max_dd_r": 0.0}
    net = [t.net_r for t in trades]
    wins = [r for r in net if r > 0]
    losses = [-r for r in net if r < 0]
    pf = (sum(wins) / sum(losses)) if sum(losses) > 0 else float("inf")
    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    for r in net:
        eq += r
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd
    return {
        "n": n,
        "net_exp_r": sum(net) / n,
        "total_r": sum(net),
        "win_rate": len(wins) / n,
        "profit_factor": pf,
        "max_dd_r": max_dd,
    }


def run_trial6() -> dict:
    actual_sha = sha256_file(H1_CSV)
    if actual_sha != EXPECTED_H1_SHA256:
        raise RuntimeError(f"H1 CSV SHA-256 mismatch: {actual_sha}")

    h1_bars = load_h1_bars(H1_CSV)
    h4_bars = rebuild_utc_h4(h1_bars)

    cand_1x = generate_candidate_trades(h4_bars, spread_mult=1.0, swap_mult=1.0)
    cand_2x = generate_candidate_trades(h4_bars, spread_mult=2.0, swap_mult=2.0)

    base_oos_1x, ai_oos_1x = apply_purged_walkforward_meta_labeler(cand_1x)
    _, ai_oos_2x = apply_purged_walkforward_meta_labeler(cand_2x)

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
    full_years = list(range(2009, 2025))  # 16 full WF OOS years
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
        "trial_number": 6,
        "strategy_id": "s3_d_h4_ai_metalabel",
        "protocol": "v2.1",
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
    print(json.dumps(run_trial6(), indent=2))
