"""Stage S3 — Trial #5 of 41: S3-A (UTC Asian-Compression London/NY H1 Breakout).

Frozen Protocol v2.0 rules (docs/s3/01_s3_market_research_and_blueprint.md):
  - Data: Verified UTC MetaQuotes-Demo H1 (2005-01-01 -> 2025-06-19 Primary).
  - ZERO Validation (2026-04-01+) or OOS (2026-08-01+) contact.
  - Asian Session Box: H1 bars with UTC hour in [0, 6] (requires >= 4 bars).
    H_A = max(high), L_A = min(low), R_A = H_A - L_A.
  - Compression Filter: 0.15 * ATR_D1(14) <= R_A <= 0.55 * ATR_D1(14) (prior completed D1 ATR).
  - Signal Window: H1 bar closes in UTC hour [7, 14] -> fills at next H1 open (08:00..15:00 UTC).
  - BUY: close > H_A and close > EMA50_H1.
  - SELL: close < L_A and close < EMA50_H1 (symmetric).
  - Max 1 trade per direction per UTC day; 1 open position at a time.
  - Risk: SL = 1.5 * ATR14_H1 (clamped [1.0, 80.0]), TP = 2.0R.
  - Zero Overnight Swap: mandatory EOD flat exit at UTC hour >= 20 bar open.
  - J4 Bid-only cost model: ask = bid + era_spread; commission = $0.07/oz ($7/lot RT);
    SL-first tie-breaking; gap-through-stop fills; 1x and 2x spread stress.
  - Controls: 200-draw matched random entry (side + holding bars + calendar era),
    2000-draw month-block bootstrap 95% CI, Long/Short split, sub-eras, yearly consistency.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import sys

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
H1_CSV = Path(r"C:\xau-trading-data\mt5_xauusd\xauusd_h1_mt5_20040611_20250619_utc.csv")
EXPECTED_H1_SHA256 = "c6405384a058e109235bf0c7e0fccdd7c9eae5c1434385ff2b125bdaa8b4cf5b"
OUT_DIR = REPO_ROOT / "results" / "s3" / "trial5_s3a_asian_breakout"

PRIMARY_START_EPOCH = int(datetime(2005, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
CUTOFF_END_EPOCH = int(datetime(2025, 6, 20, 0, 0, tzinfo=timezone.utc).timestamp())

# Frozen S3-A parameters
ATR_PERIOD = 14
EMA_PERIOD = 50
SL_ATR_MULT = 1.5
TP_R_MULT = 2.0
COMP_MIN_RATIO = 0.15
COMP_MAX_RATIO = 0.55
MIN_ASIAN_BARS = 4
MIN_STOP_PRICE = 1.00
MAX_STOP_PRICE = 80.00
COMMISSION_PER_OZ_RT = 0.07  # $7.00/lot RT (100 oz/lot)
BOOTSTRAP_DRAWS = 2000
RANDOM_DRAWS = 200
FIXED_SEED = 20261206


@dataclass(frozen=True)
class H1Bar:
    epoch: int
    ts: datetime
    o: float
    h: float
    l: float
    c: float


@dataclass(frozen=True)
class Trade:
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
    net_r: float
    exit_reason: str


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def era_spread_price(year: int, spread_mult: float = 1.0) -> float:
    """Era-adjusted XAUUSD bid-ask spread in $/oz (same J4 schedule as S2)."""
    if year <= 2011:
        base = 0.50
    elif year <= 2018:
        base = 0.35
    else:
        base = 0.25
    return base * spread_mult


def load_h1_bars(csv_path: Path = H1_CSV) -> list[H1Bar]:
    bars: list[H1Bar] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_ts = row.get("timestamp_utc") or row.get("timestamp") or row.get("time")
            if not raw_ts:
                continue
            ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).astimezone(timezone.utc)
            epoch = int(ts.timestamp())
            if epoch >= CUTOFF_END_EPOCH:
                continue
            o_val = row.get("bid_open") or row.get("open")
            h_val = row.get("bid_high") or row.get("high")
            l_val = row.get("bid_low") or row.get("low")
            c_val = row.get("bid_close") or row.get("close")
            if not (o_val and h_val and l_val and c_val):
                continue
            bars.append(
                H1Bar(
                    epoch=epoch,
                    ts=ts,
                    o=float(o_val),
                    h=float(h_val),
                    l=float(l_val),
                    c=float(c_val),
                )
            )
    bars.sort(key=lambda b: b.epoch)
    return bars


def compute_causal_indicators(bars: list[H1Bar]) -> tuple[list[float | None], list[float | None], dict[tuple[int, int, int], float]]:
    """Compute causal H1 ATR(14), H1 EMA(50), and prior-day completed D1 ATR(14)."""
    n = len(bars)
    atr_h1: list[float | None] = [None] * n
    ema50: list[float | None] = [None] * n

    # Wilder ATR(14) on H1
    trs: list[float] = []
    prev_atr: float | None = None
    for i, b in enumerate(bars):
        if i == 0:
            tr = b.h - b.l
        else:
            pc = bars[i - 1].c
            tr = max(b.h - b.l, abs(b.h - pc), abs(b.l - pc))
        trs.append(tr)
        if i == ATR_PERIOD - 1:
            prev_atr = sum(trs) / ATR_PERIOD
            atr_h1[i] = prev_atr
        elif i >= ATR_PERIOD and prev_atr is not None:
            prev_atr = (prev_atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD
            atr_h1[i] = prev_atr

    # EMA(50) on H1 closes
    k = 2.0 / (EMA_PERIOD + 1.0)
    prev_ema: float | None = None
    for i, b in enumerate(bars):
        if i == EMA_PERIOD - 1:
            prev_ema = sum(x.c for x in bars[:EMA_PERIOD]) / EMA_PERIOD
            ema50[i] = prev_ema
        elif i >= EMA_PERIOD and prev_ema is not None:
            prev_ema = b.c * k + prev_ema * (1.0 - k)
            ema50[i] = prev_ema

    # Daily bars grouped by UTC (year, month, day) -> map each day to PRIOR completed D1 ATR(14)
    by_day: dict[tuple[int, int, int], list[H1Bar]] = defaultdict(list)
    for b in bars:
        by_day[(b.ts.year, b.ts.month, b.ts.day)].append(b)

    days_sorted = sorted(by_day.keys())
    prior_d1_atr: dict[tuple[int, int, int], float] = {}
    d_trs: list[float] = []
    d_prev_close: float | None = None
    d_atr: float | None = None

    for idx, day in enumerate(days_sorted):
        if d_atr is not None:
            # Strictly causal: day sees ATR computed ONLY from days < day
            prior_d1_atr[day] = d_atr
        day_bars = by_day[day]
        dh = max(x.h for x in day_bars)
        dl = min(x.l for x in day_bars)
        dc = day_bars[-1].c
        tr = (dh - dl) if d_prev_close is None else max(dh - dl, abs(dh - d_prev_close), abs(dl - d_prev_close))
        d_prev_close = dc
        d_trs.append(tr)
        if len(d_trs) == ATR_PERIOD:
            d_atr = sum(d_trs) / ATR_PERIOD
        elif len(d_trs) > ATR_PERIOD and d_atr is not None:
            d_atr = (d_atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD

    return atr_h1, ema50, prior_d1_atr


def simulate_s3a(
    bars: list[H1Bar],
    *,
    start_epoch: int = PRIMARY_START_EPOCH,
    spread_mult: float = 1.0,
) -> list[Trade]:
    """Run causal S3-A simulation with J4 bid-only cost model and EOD flat exit."""
    atr_h1, ema50, prior_d1_atr = compute_causal_indicators(bars)

    # Precompute Asian session box per UTC day strictly from hours 0..6
    asian_high: dict[tuple[int, int, int], float] = {}
    asian_low: dict[tuple[int, int, int], float] = {}
    asian_bars_by_day: dict[tuple[int, int, int], list[H1Bar]] = defaultdict(list)
    for b in bars:
        if 0 <= b.ts.hour <= 6:
            asian_bars_by_day[(b.ts.year, b.ts.month, b.ts.day)].append(b)
    for day, abars in asian_bars_by_day.items():
        if len(abars) >= MIN_ASIAN_BARS:
            asian_high[day] = max(x.h for x in abars)
            asian_low[day] = min(x.l for x in abars)

    trades: list[Trade] = []
    in_pos = False
    pos_side = ""
    pos_entry_idx = -1
    pos_entry_epoch = 0
    pos_entry_year = 0
    pos_entry_month = 0
    pos_entry_fill = 0.0
    pos_sl = 0.0
    pos_tp = 0.0
    pos_risk = 0.0
    pos_day: tuple[int, int, int] = (0, 0, 0)

    pending_signal: tuple[str, float, tuple[int, int, int]] | None = None
    traded_side_day: set[tuple[tuple[int, int, int], str]] = set()

    for i, b in enumerate(bars):
        day = (b.ts.year, b.ts.month, b.ts.day)
        sp = era_spread_price(b.ts.year, spread_mult=spread_mult)

        # 1) Execute pending entry at bar i open (if same UTC day and before EOD)
        if pending_signal is not None and not in_pos:
            sig_side, sig_atr, sig_day = pending_signal
            pending_signal = None
            if sig_day == day and b.ts.hour < 20:
                risk = min(max(SL_ATR_MULT * sig_atr, MIN_STOP_PRICE), MAX_STOP_PRICE)
                if sig_side == "BUY":
                    fill = b.o + sp  # Buy at Ask
                    sl = fill - risk
                    tp = fill + TP_R_MULT * risk
                else:
                    fill = b.o  # Sell at Bid
                    sl = fill + risk
                    tp = fill - TP_R_MULT * risk

                in_pos = True
                pos_side = sig_side
                pos_entry_idx = i
                pos_entry_epoch = b.epoch
                pos_entry_year = b.ts.year
                pos_entry_month = b.ts.month
                pos_entry_fill = fill
                pos_sl = sl
                pos_tp = tp
                pos_risk = risk
                pos_day = day
                traded_side_day.add((day, sig_side))

        # 2) Manage open position on bar i (EOD flat first at hour >= 20 or next day, then SL-first vs TP)
        if in_pos:
            exit_fill: float | None = None
            exit_reason = ""

            if day != pos_day or b.ts.hour >= 20:
                # Mandatory EOD flat exit at bar open -> zero overnight swap
                exit_fill = b.o if pos_side == "BUY" else (b.o + sp)
                exit_reason = "eod_flat"
            else:
                if pos_side == "BUY":
                    # Exit at Bid
                    if b.o <= pos_sl:
                        exit_fill = b.o
                        exit_reason = "sl_gap"
                    elif b.l <= pos_sl:
                        exit_fill = pos_sl
                        exit_reason = "sl"
                    elif b.h >= pos_tp:
                        exit_fill = pos_tp
                        exit_reason = "tp"
                else:
                    # Short exits at Ask = Bid + sp
                    ask_o = b.o + sp
                    ask_h = b.h + sp
                    ask_l = b.l + sp
                    if ask_o >= pos_sl:
                        exit_fill = ask_o
                        exit_reason = "sl_gap"
                    elif ask_h >= pos_sl:
                        exit_fill = pos_sl
                        exit_reason = "sl"
                    elif ask_l <= pos_tp:
                        exit_fill = pos_tp
                        exit_reason = "tp"

            if exit_fill is not None:
                pnl = (exit_fill - pos_entry_fill) if pos_side == "BUY" else (pos_entry_fill - exit_fill)
                gross_r = pnl / pos_risk
                comm_r = COMMISSION_PER_OZ_RT / pos_risk
                net_r = gross_r - comm_r
                if pos_entry_epoch >= start_epoch:
                    trades.append(
                        Trade(
                            trade_id=len(trades) + 1,
                            side=pos_side,
                            entry_epoch=pos_entry_epoch,
                            exit_epoch=b.epoch,
                            entry_year=pos_entry_year,
                            entry_month=pos_entry_month,
                            bars_held=max(1, i - pos_entry_idx),
                            entry_fill=pos_entry_fill,
                            exit_fill=exit_fill,
                            initial_risk=pos_risk,
                            gross_r=gross_r,
                            comm_r=comm_r,
                            net_r=net_r,
                            exit_reason=exit_reason,
                        )
                    )
                in_pos = False

        # 3) Evaluate new signal on completed bar i close (UTC hours 7..14 -> fills next bar 8..15)
        if not in_pos and pending_signal is None and 7 <= b.ts.hour <= 14 and b.epoch >= start_epoch:
            a_atr = atr_h1[i]
            e50 = ema50[i]
            d_atr = prior_d1_atr.get(day)
            ha = asian_high.get(day)
            la = asian_low.get(day)
            if a_atr is None or e50 is None or d_atr is None or ha is None or la is None or d_atr <= 0:
                continue

            ra = ha - la
            ratio = ra / d_atr
            if not (COMP_MIN_RATIO <= ratio <= COMP_MAX_RATIO):
                continue

            if b.c > ha and b.c > e50 and (day, "BUY") not in traded_side_day:
                pending_signal = ("BUY", a_atr, day)
            elif b.c < la and b.c < e50 and (day, "SELL") not in traded_side_day:
                pending_signal = ("SELL", a_atr, day)

    return trades


def month_block_bootstrap_ci(trades: list[Trade], draws: int = BOOTSTRAP_DRAWS, seed: int = FIXED_SEED) -> tuple[float, float]:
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


def matched_random_p95(
    bars: list[H1Bar],
    trades: list[Trade],
    *,
    draws: int = RANDOM_DRAWS,
    seed: int = FIXED_SEED + 1,
    spread_mult: float = 1.0,
) -> dict[str, float]:
    """200-draw matched random-entry benchmark (same side, holding bars, and calendar year)."""
    by_year_indices: dict[int, list[int]] = defaultdict(list)
    for idx, b in enumerate(bars):
        if b.epoch >= PRIMARY_START_EPOCH and 7 <= b.ts.hour <= 15:
            by_year_indices[b.ts.year].append(idx)

    rng = random.Random(seed)
    n_bars = len(bars)
    draw_means: list[float] = []

    for _ in range(draws):
        tot = 0.0
        cnt = 0
        for t in trades:
            pool = by_year_indices.get(t.entry_year)
            if not pool:
                continue
            ei = rng.choice(pool)
            xi = min(n_bars - 1, ei + t.bars_held)
            eb = bars[ei]
            xb = bars[xi]
            sp = era_spread_price(eb.ts.year, spread_mult=spread_mult)
            if t.side == "BUY":
                efill = eb.o + sp
                xfill = xb.o
                pnl = xfill - efill
            else:
                efill = eb.o
                xfill = xb.o + sp
                pnl = efill - xfill
            net_r = (pnl - COMMISSION_PER_OZ_RT) / t.initial_risk
            tot += net_r
            cnt += 1
        draw_means.append(tot / cnt if cnt > 0 else 0.0)

    arr = np.array(draw_means, dtype=np.float64)
    return {
        "mean": float(np.mean(arr)),
        "p50": float(np.percentile(arr, 50)),
        "p95": float(np.percentile(arr, 95)),
    }


def summarize_trades(trades: list[Trade]) -> dict[str, float | int]:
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


def run_trial5() -> dict:
    actual_sha = sha256_file(H1_CSV)
    if actual_sha != EXPECTED_H1_SHA256:
        raise RuntimeError(f"H1 CSV SHA-256 mismatch: {actual_sha}")

    bars = load_h1_bars(H1_CSV)
    trades_1x = simulate_s3a(bars, start_epoch=PRIMARY_START_EPOCH, spread_mult=1.0)
    trades_2x = simulate_s3a(bars, start_epoch=PRIMARY_START_EPOCH, spread_mult=2.0)

    s1x = summarize_trades(trades_1x)
    s2x = summarize_trades(trades_2x)
    ci_low, ci_high = month_block_bootstrap_ci(trades_1x)
    ci2_low, ci2_high = month_block_bootstrap_ci(trades_2x)
    rand_ctrl = matched_random_p95(bars, trades_1x, spread_mult=1.0)

    buys = summarize_trades([t for t in trades_1x if t.side == "BUY"])
    sells = summarize_trades([t for t in trades_1x if t.side == "SELL"])

    # Yearly breakdown (2005..2024 full calendar years)
    by_year: dict[int, float] = defaultdict(float)
    for t in trades_1x:
        by_year[t.entry_year] += t.net_r
    full_years = [y for y in range(2005, 2025)]
    pos_years = sum(1 for y in full_years if by_year[y] > 0)

    # Sub-eras
    era1 = summarize_trades([t for t in trades_1x if 2005 <= t.entry_year <= 2011])
    era2 = summarize_trades([t for t in trades_1x if 2012 <= t.entry_year <= 2018])
    era3 = summarize_trades([t for t in trades_1x if t.entry_year >= 2019])

    gates = {
        "G1_min_trades_300": s1x["n"] >= 300,
        "G2_net_exp_gt_0.10R": s1x["net_exp_r"] > 0.10,
        "G3_ci95_low_gt_0": ci_low > 0.0,
        "G4_beats_random_p95": s1x["net_exp_r"] > rand_ctrl["p95"],
        "G5_2x_spread_positive": s2x["net_exp_r"] > 0.0,
        "G6_pos_years_ge_12_of_20": pos_years >= 12,
        "G7_both_sides_non_destructive": (buys["net_exp_r"] > 0.0) and (sells["net_exp_r"] >= -0.02),
    }
    passed_all = all(gates.values())
    verdict = "PASS_PRIMARY_CANDIDATE" if passed_all else ("INCONCLUSIVE" if ci_low <= 0.0 <= ci_high else "FAIL_PRIMARY")

    summary = {
        "trial_number": 5,
        "strategy_id": "s3_a_asian_compression_orb",
        "protocol": "v2.0",
        "h1_csv_sha256": actual_sha,
        "window": "2005-01-01 -> 2025-06-19 (Primary; Validation & OOS locked)",
        "primary_1x": {**s1x, "ci95": [ci_low, ci_high], "r_per_year": s1x["total_r"] / 20.47},
        "stress_2x_spread": {**s2x, "ci95": [ci2_low, ci2_high]},
        "matched_random_200": rand_ctrl,
        "long_split": buys,
        "short_split": sells,
        "sub_eras": {"2005_2011": era1, "2012_2018": era2, "2019_2025": era3},
        "positive_full_years": f"{pos_years}/20",
        "gates": gates,
        "verdict": verdict,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / "summary.json"
    out_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_trial5()
    print(json.dumps(res, indent=2))
