"""Trial #15 — Pre-registered S4-B Bidirectional D1 Macro Trend Breakout.

100% Rule-Based (NO AI/ML, zero fitted weights).
Follows docs/s4/02_s4b_d1_trend_preregistration_v1.md verbatim.
Includes realistic tick-derived costs AND overnight swap financing.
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
from research.strategy_s3.s3d_h4_ai_metalabel import (
    count_rollover_nights,
    era_annual_swap_rate,
)
from research.strategy_s4.run_s4a_h1_breakout import bailey_dsr

SEED = 20261215
OOS_START_YEAR = 2009
EMA_PERIOD = 50
DONCHIAN_ENTRY = 20
DONCHIAN_EXIT = 10
ATR_PERIOD = 20
INIT_SL_ATR_MULT = 2.5
TRAIL_ATR_MULT = 3.0
BASE_COST_PER_OZ = 0.31
BOOTSTRAP_DRAWS = 2000
RANDOM_DRAWS = 200
HONEST_TRIAL_COUNT = 15

OUT_DIR = Path("results/s4/trial15_s4b_d1_trend")


@dataclass(frozen=True)
class D1Bar:
    day: str
    ts_open: datetime
    ts_close: datetime
    o: float
    h: float
    l: float
    c: float


@dataclass
class D1Trade:
    entry_idx: int
    exit_idx: int
    year: int
    quarter: str
    side: str
    entry_price: float
    exit_price: float
    init_risk: float
    hold_days: int
    swap_cost_oz: float
    gross_r: float
    net_r: float
    exit_reason: str


def aggregate_utc_d1(h1_bars: list[H1Bar]) -> list[D1Bar]:
    grouped: dict[str, list[H1Bar]] = defaultdict(list)
    for b in h1_bars:
        day = b.ts.strftime("%Y-%m-%d")
        grouped[day].append(b)
    d1: list[D1Bar] = []
    for day in sorted(grouped.keys()):
        bs = grouped[day]
        # Skip tiny Sunday-evening partial sessions (< 6 H1 bars) from distorting D1 ATR/Donchian
        if len(bs) < 6:
            continue
        d1.append(
            D1Bar(
                day=day,
                ts_open=bs[0].ts,
                ts_close=bs[-1].ts,
                o=bs[0].o,
                h=max(x.h for x in bs),
                l=min(x.l for x in bs),
                c=bs[-1].c,
            )
        )
    return d1


def compute_ema_and_atr(bars: list[D1Bar]) -> tuple[np.ndarray, np.ndarray]:
    n = len(bars)
    ema = np.full(n, np.nan)
    atr = np.full(n, np.nan)
    k = 2.0 / (EMA_PERIOD + 1.0)
    closes = [b.c for b in bars]
    ema_val = float(np.mean(closes[:EMA_PERIOD]))
    ema[EMA_PERIOD - 1] = ema_val
    for i in range(EMA_PERIOD, n):
        ema_val = closes[i] * k + ema_val * (1.0 - k)
        ema[i] = ema_val

    tr = np.zeros(n)
    for i in range(1, n):
        tr[i] = max(bars[i].h - bars[i].l, abs(bars[i].h - bars[i - 1].c), abs(bars[i].l - bars[i - 1].c))
    atr_val = float(np.mean(tr[1 : ATR_PERIOD + 1]))
    atr[ATR_PERIOD] = atr_val
    for i in range(ATR_PERIOD + 1, n):
        atr_val = (atr_val * (ATR_PERIOD - 1) + tr[i]) / ATR_PERIOD
        atr[i] = atr_val
    return ema, atr


def simulate_d1_exit(
    bars: list[D1Bar],
    atr: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    entry_idx: int,
    side: str,
    cost_per_oz: float,
) -> D1Trade | None:
    sig_idx = entry_idx - 1
    atr_entry = float(atr[sig_idx])
    if math.isnan(atr_entry) or atr_entry <= 0.0:
        return None
    entry_price = bars[entry_idx].o
    init_risk = INIT_SL_ATR_MULT * atr_entry
    if init_risk < 2.0:
        return None

    stop = entry_price - init_risk if side == "BUY" else entry_price + init_risk
    peak = entry_price
    trough = entry_price

    n = len(bars)
    exit_idx = n - 1
    exit_price = bars[n - 1].c
    exit_reason = "END_OF_DATA"

    for j in range(entry_idx, n):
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
            if not math.isnan(atr_j) and atr_j > 0.0:
                cand = peak - TRAIL_ATR_MULT * atr_j
                if cand > stop:
                    stop = cand
            # Classic 10-day Donchian channel exit on completed bar j -> fill at j+1 open
            if j >= DONCHIAN_EXIT and j + 1 < n:
                ch_lo = float(np.min(lows[j - DONCHIAN_EXIT : j]))
                if b.c < ch_lo:
                    exit_idx = j + 1
                    exit_price = bars[j + 1].o
                    exit_reason = "DONCHIAN_10_EXIT"
                    break
        else:
            if b.h >= stop:
                exit_idx = j
                exit_price = max(b.o, stop)
                exit_reason = "STOP_OR_TRAIL"
                break
            if b.l < trough:
                trough = b.l
            atr_j = float(atr[j])
            if not math.isnan(atr_j) and atr_j > 0.0:
                cand = trough + TRAIL_ATR_MULT * atr_j
                if cand < stop:
                    stop = cand
            if j >= DONCHIAN_EXIT and j + 1 < n:
                ch_hi = float(np.max(highs[j - DONCHIAN_EXIT : j]))
                if b.c > ch_hi:
                    exit_idx = j + 1
                    exit_price = bars[j + 1].o
                    exit_reason = "DONCHIAN_10_EXIT"
                    break

    t_in = bars[entry_idx].ts_open
    t_out = bars[exit_idx].ts_close
    nights = count_rollover_nights(int(t_in.timestamp()), int(t_out.timestamp()))
    ann_rate = era_annual_swap_rate(t_in.year)
    swap_cost_oz = entry_price * ann_rate * (nights / 365.0)

    pnl_price = (exit_price - entry_price) if side == "BUY" else (entry_price - exit_price)
    gross_r = pnl_price / init_risk
    net_r = (pnl_price - cost_per_oz - swap_cost_oz) / init_risk
    q_num = (t_in.month - 1) // 3 + 1
    return D1Trade(
        entry_idx=entry_idx,
        exit_idx=exit_idx,
        year=t_in.year,
        quarter=f"{t_in.year}-Q{q_num}",
        side=side,
        entry_price=entry_price,
        exit_price=exit_price,
        init_risk=init_risk,
        hold_days=max(1, (t_out - t_in).days),
        swap_cost_oz=swap_cost_oz,
        gross_r=gross_r,
        net_r=net_r,
        exit_reason=exit_reason,
    )


def run_d1_strategy(
    bars: list[D1Bar],
    ema: np.ndarray,
    atr: np.ndarray,
    cost_per_oz: float,
) -> list[D1Trade]:
    highs = np.array([b.h for b in bars], dtype=float)
    lows = np.array([b.l for b in bars], dtype=float)
    trades: list[D1Trade] = []
    n = len(bars)
    i = max(EMA_PERIOD, DONCHIAN_ENTRY, ATR_PERIOD) + 1
    while i < n - 1:
        entry_idx = i + 1
        if bars[entry_idx].ts_open.year < OOS_START_YEAR:
            i += 1
            continue
        ema_i = float(ema[i])
        if math.isnan(ema_i):
            i += 1
            continue
        don_hi = float(np.max(highs[i - DONCHIAN_ENTRY : i]))
        don_lo = float(np.min(lows[i - DONCHIAN_ENTRY : i]))
        c_i = bars[i].c

        side: str | None = None
        if c_i > ema_i and c_i > don_hi:
            side = "BUY"
        elif c_i < ema_i and c_i < don_lo:
            side = "SELL"

        if side is None:
            i += 1
            continue

        tr = simulate_d1_exit(bars, atr, highs, lows, entry_idx, side, cost_per_oz)
        if tr is None:
            i += 1
            continue
        trades.append(tr)
        i = tr.exit_idx + 1
    return trades


def summarize(trades: list[D1Trade]) -> dict[str, Any]:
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
        "avg_hold_days": round(float(np.mean([t.hold_days for t in trades])), 1),
    }


def quarter_block_bootstrap_ci(trades: list[D1Trade], seed: int) -> tuple[float, float]:
    by_q: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        by_q[t.quarter].append(t.net_r)
    qs = sorted(by_q.keys())
    rng = random.Random(seed)
    means: list[float] = []
    q_count = len(qs)
    for _ in range(BOOTSTRAP_DRAWS):
        tot = 0.0
        cnt = 0
        for _ in range(q_count):
            vals = by_q[qs[rng.randrange(q_count)]]
            tot += sum(vals)
            cnt += len(vals)
        if cnt > 0:
            means.append(tot / cnt)
    means.sort()
    return round(means[int(0.025 * len(means))], 4), round(means[int(0.975 * len(means))], 4)


def matched_random_control(
    bars: list[D1Bar],
    atr: np.ndarray,
    trades: list[D1Trade],
    cost_per_oz: float,
    seed: int,
) -> dict[str, float]:
    highs = np.array([b.h for b in bars], dtype=float)
    lows = np.array([b.l for b in bars], dtype=float)
    pool_by_year: dict[int, list[int]] = defaultdict(list)
    for idx in range(max(EMA_PERIOD, DONCHIAN_ENTRY, ATR_PERIOD) + 2, len(bars) - 2):
        yr = bars[idx].ts_open.year
        if yr >= OOS_START_YEAR and not math.isnan(atr[idx - 1]):
            pool_by_year[yr].append(idx)

    counts_by_year: dict[int, list[str]] = defaultdict(list)
    for t in trades:
        counts_by_year[t.year].append(t.side)

    rng = random.Random(seed + 77)
    draw_means: list[float] = []
    for _ in range(RANDOM_DRAWS):
        rs: list[float] = []
        for yr, sides in counts_by_year.items():
            pool = pool_by_year.get(yr, [])
            if not pool:
                continue
            for idx, side in zip(rng.choices(pool, k=len(sides)), sides):
                tr = simulate_d1_exit(bars, atr, highs, lows, idx, side, cost_per_oz)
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
    h1_bars = load_h1_bars(H1_CSV)
    d1_bars = aggregate_utc_d1(h1_bars)
    ema, atr = compute_ema_and_atr(d1_bars)

    t1 = run_d1_strategy(d1_bars, ema, atr, BASE_COST_PER_OZ)
    t2 = run_d1_strategy(d1_bars, ema, atr, BASE_COST_PER_OZ * 2.0)
    t3 = run_d1_strategy(d1_bars, ema, atr, BASE_COST_PER_OZ * 3.0)

    s1, s2, s3 = summarize(t1), summarize(t2), summarize(t3)
    ci1 = quarter_block_bootstrap_ci(t1, SEED)
    ci2 = quarter_block_bootstrap_ci(t2, SEED)
    ci3 = quarter_block_bootstrap_ci(t3, SEED)

    rs1 = np.array([t.net_r for t in t1], dtype=float)
    sr_pt = float(np.mean(rs1) / np.std(rs1, ddof=1)) if len(rs1) > 2 else 0.0
    dsr_repo_15 = float(deflated_sharpe_probability(sr_pt, len(rs1), HONEST_TRIAL_COUNT))
    dsr_bailey_15 = bailey_dsr(rs1, HONEST_TRIAL_COUNT)

    rand_ctrl = matched_random_control(d1_bars, atr, t1, BASE_COST_PER_OZ, SEED)

    long_sum = summarize([t for t in t1 if t.side == "BUY"])
    short_sum = summarize([t for t in t1 if t.side == "SELL"])

    by_year: dict[int, list[D1Trade]] = defaultdict(list)
    for t in t1:
        by_year[t.year].append(t)
    year_totals = {yr: round(sum(t.net_r for t in ts), 4) for yr, ts in sorted(by_year.items())}
    best_year = max(year_totals, key=lambda y: year_totals[y])
    ex_best = [t for t in t1 if t.year != best_year]
    ex_best_sum = summarize(ex_best)
    ex_best_ci = quarter_block_bootstrap_ci(ex_best, SEED + 7)

    regimes = [
        ("2009-2011 Bull", 2009, 2011),
        ("2012-2015 Bear", 2012, 2015),
        ("2016-2018 Sideways", 2016, 2018),
        ("2019-2023 Macro Bull", 2019, 2023),
        ("2024-2025 Breakout Bull", 2024, 2025),
    ]
    regime_table = {
        label: summarize([t for t in t1 if y0 <= t.year <= y1])
        for label, y0, y1 in regimes
    }

    gates = {
        "G1_beats_random_p95": bool(s1["net_exp_r"] > rand_ctrl["p95_r"]),
        "G2_ci_lo_gt_0": bool(ci1[0] > 0.0),
        "G3_dsr_ge_095": bool(dsr_repo_15 >= 0.95 and dsr_bailey_15 >= 0.95),
        "G4_ex_best_year": bool(ex_best_sum["net_exp_r"] > 0.0 and ex_best_ci[0] > 0.0),
        "G5_both_sides_and_2x_cost": bool(
            long_sum["net_exp_r"] >= -0.05
            and short_sum["net_exp_r"] >= -0.05
            and ci2[0] > 0.0
        ),
    }

    report = {
        "trial_number": HONEST_TRIAL_COUNT,
        "strategy": "s4_b_d1_macro_trend",
        "d1_bars_count": len(d1_bars),
        "summary_1x": s1,
        "ci95_1x": list(ci1),
        "summary_2x": s2,
        "ci95_2x": list(ci2),
        "summary_3x": s3,
        "ci95_3x": list(ci3),
        "sr_per_trade": round(sr_pt, 4),
        "dsr_repo_n15": round(dsr_repo_15, 4),
        "dsr_bailey_n15": round(dsr_bailey_15, 4),
        "matched_random_control": rand_ctrl,
        "long_split": long_sum,
        "short_split": short_sum,
        "best_year": best_year,
        "best_year_r": year_totals[best_year],
        "ex_best_year": ex_best_sum,
        "ex_best_year_ci95": list(ex_best_ci),
        "regimes": regime_table,
        "gates": gates,
        "verdict": "PASS" if all(gates.values()) else "FAIL",
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
