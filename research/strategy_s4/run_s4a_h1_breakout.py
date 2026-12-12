"""Trial #14 — Pre-registered S4-A Bidirectional H1 Volatility-Expansion Breakout.

100% Rule-Based (NO AI/ML, zero fitted weights).
Follows docs/s4/01_s4a_preregistration_v1.md verbatim.
Does NOT touch locked 2026-04-01 -> 2026-11-28 partition.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
from typing import Any

import numpy as np

from research.strategy_s2.validation.metrics import deflated_sharpe_probability
from research.strategy_s3.s3a_asian_breakout import (
    EXPECTED_H1_SHA256,
    H1_CSV,
    H1Bar,
    load_h1_bars,
    sha256_file,
)

SEED = 20261210
OOS_START_YEAR = 2009
D1_EMA_PERIOD = 50
DONCHIAN_LOOKBACK = 48
ADX_PERIOD = 14
ADX_MIN = 20.0
ATR_PERIOD = 14
INIT_SL_ATR_MULT = 2.0
TRAIL_ATR_MULT = 2.5
MAX_HOLD_BARS = 72
ACTIVE_OPEN_HOURS = set(range(7, 20))  # 07:00 .. 19:00 UTC

# Empirical tick-derived spread ($0.14) + commission ($0.07) + slippage ($0.10)
BASE_COST_PER_OZ = 0.31
BOOTSTRAP_DRAWS = 2000
RANDOM_DRAWS = 200
HONEST_TRIAL_COUNT = 14

OUT_DIR = Path("results/s4/trial14_s4a_h1_breakout")


@dataclass
class TradeResult:
    entry_idx: int
    exit_idx: int
    entry_ts: int
    exit_ts: int
    year: int
    ym: str
    side: str
    entry_price: float
    exit_price: float
    init_risk: float
    gross_r: float
    net_r: float
    exit_reason: str


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    # Acklam approximation for standard normal inverse CDF
    p = min(max(p, 1e-12), 1.0 - 1e-12)
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00]
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    )


def bailey_dsr(returns: np.ndarray, n_trials: int) -> float:
    n = len(returns)
    if n < 3:
        return 0.0
    mu = float(np.mean(returns))
    sd = float(np.std(returns, ddof=1))
    if sd <= 1e-12:
        return 0.0
    sr = mu / sd
    z = (returns - mu) / sd
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))
    euler = 0.5772156649015329
    if n_trials <= 1:
        sr_star = 0.0
    else:
        sr_star = math.sqrt(1.0 / max(n - 1, 1)) * (
            (1.0 - euler) * _norm_ppf(1.0 - 1.0 / n_trials)
            + euler * _norm_ppf(1.0 - 1.0 / (n_trials * math.e))
        )
    denom_sq = max(1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr ** 2), 1e-9)
    z_stat = ((sr - sr_star) * math.sqrt(n - 1)) / math.sqrt(denom_sq)
    return float(_norm_cdf(z_stat))


def build_prior_d1_ema_map(bars: list[H1Bar]) -> dict[str, tuple[float, float]]:
    """Map UTC date string 'YYYY-MM-DD' -> (prior_day_close, prior_day_ema50). Strictly causal."""
    day_closes: list[tuple[str, float]] = []
    cur_day = None
    cur_close = 0.0
    for b in bars:
        day = b.ts.strftime("%Y-%m-%d")
        if cur_day is not None and day != cur_day:
            day_closes.append((cur_day, cur_close))
        cur_day = day
        cur_close = b.c
    if cur_day is not None:
        day_closes.append((cur_day, cur_close))

    k = 2.0 / (D1_EMA_PERIOD + 1.0)
    prior_map: dict[str, tuple[float, float]] = {}
    ema = 0.0
    for idx, (day, close) in enumerate(day_closes):
        if idx == 0:
            ema = close
        elif idx < D1_EMA_PERIOD:
            ema = sum(c for _, c in day_closes[: idx + 1]) / (idx + 1)
        else:
            ema = close * k + ema * (1.0 - k)
        if idx >= D1_EMA_PERIOD and idx + 1 < len(day_closes):
            next_day = day_closes[idx + 1][0]
            prior_map[next_day] = (close, ema)
    return prior_map


def compute_atr_and_adx(bars: list[H1Bar], period: int = 14) -> tuple[np.ndarray, np.ndarray]:
    n = len(bars)
    atr = np.full(n, np.nan)
    adx = np.full(n, np.nan)
    tr = np.zeros(n)
    plus_dm = np.zeros(n)
    minus_dm = np.zeros(n)

    for i in range(1, n):
        h, l, pc = bars[i].h, bars[i].l, bars[i - 1].c
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
        up = h - bars[i - 1].h
        dn = bars[i - 1].l - l
        plus_dm[i] = up if (up > dn and up > 0.0) else 0.0
        minus_dm[i] = dn if (dn > up and dn > 0.0) else 0.0

    atr_s = float(np.mean(tr[1 : period + 1]))
    pdm_s = float(np.mean(plus_dm[1 : period + 1]))
    mdm_s = float(np.mean(minus_dm[1 : period + 1]))
    atr[period] = atr_s

    dx_vals = np.full(n, np.nan)
    for i in range(period + 1, n):
        atr_s = (atr_s * (period - 1) + tr[i]) / period
        pdm_s = (pdm_s * (period - 1) + plus_dm[i]) / period
        mdm_s = (mdm_s * (period - 1) + minus_dm[i]) / period
        atr[i] = atr_s
        if atr_s > 1e-12:
            pdi = 100.0 * pdm_s / atr_s
            mdi = 100.0 * mdm_s / atr_s
            sdi = pdi + mdi
            dx_vals[i] = 100.0 * abs(pdi - mdi) / sdi if sdi > 1e-12 else 0.0

    start_adx = 2 * period
    valid_dx = dx_vals[period + 1 : start_adx + 1]
    adx_val = float(np.nanmean(valid_dx))
    adx[start_adx] = adx_val
    for i in range(start_adx + 1, n):
        if not math.isnan(dx_vals[i]):
            adx_val = (adx_val * (period - 1) + dx_vals[i]) / period
            adx[i] = adx_val
    return atr, adx


def simulate_exit(
    bars: list[H1Bar],
    atr: np.ndarray,
    entry_idx: int,
    side: str,
    cost_per_oz: float,
) -> TradeResult | None:
    sig_idx = entry_idx - 1
    atr_entry = float(atr[sig_idx])
    if math.isnan(atr_entry) or atr_entry <= 0.0:
        return None
    entry_price = bars[entry_idx].o
    init_risk = INIT_SL_ATR_MULT * atr_entry
    if init_risk < 1.0:
        return None

    stop = entry_price - init_risk if side == "BUY" else entry_price + init_risk
    peak = entry_price
    trough = entry_price

    max_exit_idx = min(entry_idx + MAX_HOLD_BARS, len(bars) - 1)
    exit_idx = max_exit_idx
    exit_price = bars[max_exit_idx].o
    exit_reason = "TIME_72H"

    for j in range(entry_idx, max_exit_idx):
        b = bars[j]
        if side == "BUY":
            if b.l <= stop:
                exit_idx = j
                exit_price = min(b.o, stop)
                exit_reason = "STOP_OR_TRAIL"
                break
            if b.h > peak:
                peak = b.h
            atr_j = float(atr[j])
            if not math.isnan(atr_j) and atr_j > 0:
                cand_stop = peak - TRAIL_ATR_MULT * atr_j
                if cand_stop > stop:
                    stop = cand_stop
        else:
            if b.h >= stop:
                exit_idx = j
                exit_price = max(b.o, stop)
                exit_reason = "STOP_OR_TRAIL"
                break
            if b.l < trough:
                trough = b.l
            atr_j = float(atr[j])
            if not math.isnan(atr_j) and atr_j > 0:
                cand_stop = trough + TRAIL_ATR_MULT * atr_j
                if cand_stop < stop:
                    stop = cand_stop

    pnl_price = (exit_price - entry_price) if side == "BUY" else (entry_price - exit_price)
    gross_r = pnl_price / init_risk
    net_r = (pnl_price - cost_per_oz) / init_risk
    dt = bars[entry_idx].ts
    return TradeResult(
        entry_idx=entry_idx,
        exit_idx=exit_idx,
        entry_ts=int(bars[entry_idx].ts.timestamp()),
        exit_ts=int(bars[exit_idx].ts.timestamp()),
        year=dt.year,
        ym=dt.strftime("%Y-%m"),
        side=side,
        entry_price=entry_price,
        exit_price=exit_price,
        init_risk=init_risk,
        gross_r=gross_r,
        net_r=net_r,
        exit_reason=exit_reason,
    )


def run_strategy(
    bars: list[H1Bar],
    atr: np.ndarray,
    adx: np.ndarray,
    prior_d1: dict[str, tuple[float, float]],
    cost_per_oz: float,
) -> list[TradeResult]:
    highs = np.array([b.h for b in bars], dtype=float)
    lows = np.array([b.l for b in bars], dtype=float)
    trades: list[TradeResult] = []
    n = len(bars)
    i = DONCHIAN_LOOKBACK + 1
    while i < n - 1:
        entry_idx = i + 1
        dt_entry = bars[entry_idx].ts
        if dt_entry.year < OOS_START_YEAR:
            i += 1
            continue
        if dt_entry.hour not in ACTIVE_OPEN_HOURS:
            i += 1
            continue
        adx_val = float(adx[i])
        if math.isnan(adx_val) or adx_val < ADX_MIN:
            i += 1
            continue

        day_str = dt_entry.strftime("%Y-%m-%d")
        d1_ctx = prior_d1.get(day_str)
        if d1_ctx is None:
            i += 1
            continue
        d1_close, d1_ema = d1_ctx

        don_hi = float(np.max(highs[i - DONCHIAN_LOOKBACK : i]))
        don_lo = float(np.min(lows[i - DONCHIAN_LOOKBACK : i]))
        close_i = bars[i].c

        side: str | None = None
        if d1_close > d1_ema and close_i > don_hi:
            side = "BUY"
        elif d1_close < d1_ema and close_i < don_lo:
            side = "SELL"

        if side is None:
            i += 1
            continue

        tr = simulate_exit(bars, atr, entry_idx, side, cost_per_oz)
        if tr is None:
            i += 1
            continue
        trades.append(tr)
        i = tr.exit_idx + 1
    return trades


def summarize(trades: list[TradeResult]) -> dict[str, Any]:
    if not trades:
        return {"n": 0, "net_exp_r": 0.0, "total_r": 0.0, "pf": 0.0, "wr": 0.0, "max_dd_r": 0.0}
    rs = np.array([t.net_r for t in trades], dtype=float)
    wins = rs[rs > 0]
    losses = rs[rs < 0]
    pf = float(np.sum(wins) / abs(np.sum(losses))) if len(losses) > 0 and abs(np.sum(losses)) > 1e-12 else 999.0
    eq = np.cumsum(rs)
    peak = np.maximum.accumulate(np.insert(eq, 0, 0.0))[1:]
    dd = peak - eq
    return {
        "n": int(len(rs)),
        "net_exp_r": round(float(np.mean(rs)), 4),
        "total_r": round(float(np.sum(rs)), 4),
        "pf": round(pf, 3),
        "wr": round(float(np.mean(rs > 0)), 4),
        "max_dd_r": round(float(np.max(dd)) if len(dd) else 0.0, 3),
    }


def month_block_bootstrap_ci(trades: list[TradeResult], seed: int) -> tuple[float, float]:
    by_ym: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        by_ym[t.ym].append(t.net_r)
    months = sorted(by_ym.keys())
    rng = random.Random(seed)
    means: list[float] = []
    m_count = len(months)
    for _ in range(BOOTSTRAP_DRAWS):
        tot = 0.0
        cnt = 0
        for _ in range(m_count):
            vals = by_ym[months[rng.randrange(m_count)]]
            tot += sum(vals)
            cnt += len(vals)
        if cnt > 0:
            means.append(tot / cnt)
    means.sort()
    lo = means[int(0.025 * len(means))]
    hi = means[int(0.975 * len(means))]
    return round(lo, 4), round(hi, 4)


def matched_random_control(
    bars: list[H1Bar],
    atr: np.ndarray,
    trades: list[TradeResult],
    cost_per_oz: float,
    seed: int,
) -> dict[str, float]:
    # Pool of valid entry indices per year (active hours, valid ATR)
    pool_by_year: dict[int, list[int]] = defaultdict(list)
    for idx in range(DONCHIAN_LOOKBACK + 2, len(bars) - MAX_HOLD_BARS - 1):
        dt = bars[idx].ts
        if dt.year >= OOS_START_YEAR and dt.hour in ACTIVE_OPEN_HOURS and not math.isnan(atr[idx - 1]):
            pool_by_year[dt.year].append(idx)

    # Exact per-year (BUY, SELL) counts from actual S4-A trades
    counts_by_year: dict[int, list[str]] = defaultdict(list)
    for t in trades:
        counts_by_year[t.year].append(t.side)

    rng = random.Random(seed + 99)
    draw_means: list[float] = []
    for _ in range(RANDOM_DRAWS):
        rs: list[float] = []
        for yr, sides in counts_by_year.items():
            pool = pool_by_year.get(yr, [])
            if not pool:
                continue
            chosen = rng.choices(pool, k=len(sides))
            for idx, side in zip(chosen, sides):
                tr = simulate_exit(bars, atr, idx, side, cost_per_oz)
                if tr is not None:
                    rs.append(tr.net_r)
        if rs:
            draw_means.append(float(np.mean(rs)))
    draw_means.sort()
    return {
        "draws": len(draw_means),
        "mean_r": round(float(np.mean(draw_means)), 4),
        "p95_r": round(draw_means[int(0.95 * len(draw_means))], 4),
    }


def main() -> None:
    h1_sha = sha256_file(H1_CSV)
    assert h1_sha == EXPECTED_H1_SHA256, f"H1 CSV SHA mismatch: {h1_sha}"
    bars = load_h1_bars(H1_CSV)
    prior_d1 = build_prior_d1_ema_map(bars)
    atr, adx = compute_atr_and_adx(bars, ATR_PERIOD)

    trades_1x = run_strategy(bars, atr, adx, prior_d1, BASE_COST_PER_OZ)
    trades_2x = run_strategy(bars, atr, adx, prior_d1, BASE_COST_PER_OZ * 2.0)
    trades_3x = run_strategy(bars, atr, adx, prior_d1, BASE_COST_PER_OZ * 3.0)

    s1 = summarize(trades_1x)
    s2 = summarize(trades_2x)
    s3 = summarize(trades_3x)
    ci_1x = month_block_bootstrap_ci(trades_1x, SEED)
    ci_2x = month_block_bootstrap_ci(trades_2x, SEED)
    ci_3x = month_block_bootstrap_ci(trades_3x, SEED)

    rs_1x = np.array([t.net_r for t in trades_1x], dtype=float)
    sr_per_trade = float(np.mean(rs_1x) / np.std(rs_1x, ddof=1)) if len(rs_1x) > 2 else 0.0
    dsr_repo_14 = float(deflated_sharpe_probability(sr_per_trade, len(rs_1x), HONEST_TRIAL_COUNT))
    dsr_bailey_14 = bailey_dsr(rs_1x, HONEST_TRIAL_COUNT)

    rand_ctrl = matched_random_control(bars, atr, trades_1x, BASE_COST_PER_OZ, SEED)

    long_sum = summarize([t for t in trades_1x if t.side == "BUY"])
    short_sum = summarize([t for t in trades_1x if t.side == "SELL"])

    by_year: dict[int, list[TradeResult]] = defaultdict(list)
    for t in trades_1x:
        by_year[t.year].append(t)
    year_totals = {yr: round(sum(t.net_r for t in ts), 4) for yr, ts in sorted(by_year.items())}
    best_year = max(year_totals, key=lambda y: year_totals[y])
    ex_best_trades = [t for t in trades_1x if t.year != best_year]
    ex_best_sum = summarize(ex_best_trades)
    ex_best_ci = month_block_bootstrap_ci(ex_best_trades, SEED + 7)

    regimes = [
        ("2009-2011 Bull", 2009, 2011),
        ("2012-2015 Bear", 2012, 2015),
        ("2016-2018 Sideways", 2016, 2018),
        ("2019-2023 Macro Bull", 2019, 2023),
        ("2024-2025 Breakout Bull", 2024, 2025),
    ]
    regime_table = {
        label: summarize([t for t in trades_1x if y0 <= t.year <= y1])
        for label, y0, y1 in regimes
    }

    gates = {
        "G1_n_ge_300": bool(s1["n"] >= 300),
        "G2_beats_random_p95": bool(s1["net_exp_r"] > rand_ctrl["p95_r"]),
        "G3_ci_lo_gt_0": bool(ci_1x[0] > 0.0),
        "G4_dsr_ge_095": bool(dsr_repo_14 >= 0.95 and dsr_bailey_14 >= 0.95),
        "G5_ex_best_year": bool(ex_best_sum["net_exp_r"] > 0.0 and ex_best_ci[0] > 0.0),
        "G6_both_sides_and_2x_cost": bool(
            long_sum["net_exp_r"] >= -0.05
            and short_sum["net_exp_r"] >= -0.05
            and ci_2x[0] > 0.0
        ),
    }
    all_pass = all(gates.values())

    report = {
        "trial_number": HONEST_TRIAL_COUNT,
        "strategy": "s4_a_h1_vol_breakout",
        "h1_sha256": h1_sha,
        "summary_1x": s1,
        "ci95_1x": list(ci_1x),
        "summary_2x": s2,
        "ci95_2x": list(ci_2x),
        "summary_3x": s3,
        "ci95_3x": list(ci_3x),
        "sr_per_trade": round(sr_per_trade, 4),
        "dsr_repo_n14": round(dsr_repo_14, 4),
        "dsr_bailey_n14": round(dsr_bailey_14, 4),
        "matched_random_control": rand_ctrl,
        "long_split": long_sum,
        "short_split": short_sum,
        "best_year": best_year,
        "best_year_r": year_totals[best_year],
        "ex_best_year": ex_best_sum,
        "ex_best_year_ci95": list(ex_best_ci),
        "regimes": regime_table,
        "gates": gates,
        "verdict": "PASS" if all_pass else "FAIL",
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
