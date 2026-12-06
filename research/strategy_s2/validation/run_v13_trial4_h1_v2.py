"""Protocol v1.3 — Trial #4 of 41: H1-V2 (H4 Time-Series Momentum / Donchian Breakout).

Frozen rules (docs/s2/10_protocol_v1_3_preregistration_draft.md):
  - Data: Verified UTC MetaQuotes-Demo H1 (2005-01-01 -> 2025-06-19 Primary; 2004 sensitivity only).
  - ZERO Validation (2026-04-01+) or OOS (2026-08-01+) contact.
  - H4 & D1 rebuilt causally in true UTC from H1.
  - Entry: H4 close > 40-bar Donchian high & completed D1 40-day return > 0 (BUY), or symmetric SELL.
    Fills at next H4 open (no new entries filling during 21:00-01:00 UTC rollover).
  - J4 Bid-only cost model: ask = bid + era_spread; shorts stop out on ask_high; A2 SL-first & gap-through-stop;
    monotonic 2.5x ATR_H4(14) Chandelier trail; multi-day swap financing (triple-swap Wednesday);
    1x/2x spread stress + 1x/2x swap stress.
  - K7 controls: 200-draw matched random entry (side + holding time + calendar era), direction placebo,
    time-in-market-matched buy-and-hold benchmark, Long/Short split, sub-eras (2005-2011, 2012-2018,
    2019-2025-06), yearly consistency (>=10/20 yrs, >=2/3 sub-eras, leave-best-year-out if max_year > 35%).
  - K5/L3 gates: N >= 300 realized trades; month-block bootstrap 95% CI low > 0 (B=2000, 245 months);
    CI including 0 -> INCONCLUSIVE.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import median
import subprocess
import sys

import numpy as np

from research.strategy_s2.validation.metrics import deflated_sharpe_probability
from research.strategy_s2.validation.trials_ledger import append_trial

REPO_ROOT = Path(__file__).resolve().parents[3]
H1_CSV = Path(r"C:\xau-trading-data\mt5_xauusd\xauusd_h1_mt5_20040611_20250619_utc.csv")
EXPECTED_H1_SHA256 = "c6405384a058e109235bf0c7e0fccdd7c9eae5c1434385ff2b125bdaa8b4cf5b"
MANIFEST_PATH = REPO_ROOT / "docs" / "s2" / "MANIFEST_v1.3.sha256"
PROTOCOL_PATH = REPO_ROOT / "docs" / "s2" / "10_protocol_v1_3_preregistration_draft.md"
LEDGER_PATH = REPO_ROOT / "results" / "s2" / "trials_ledger.jsonl"
OUT_DIR = REPO_ROOT / "results" / "s2" / "v13_trial4_h1_v2"

PRIMARY_START_EPOCH = int(datetime(2005, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
CUTOFF_END_EPOCH = int(datetime(2025, 6, 20, 0, 0, tzinfo=timezone.utc).timestamp())

# Frozen H1-V2 parameters
DONCHIAN_L = 40
D1_LOOKBACK_K = 40
ATR_PERIOD = 14
ATR_MULT = 2.5
MIN_STOP_PRICE = 1.00    # 100 pts
MAX_STOP_PRICE = 150.00  # 15,000 pts
EST_RISK_PER_R_PCT = 0.5
BOOTSTRAP_DRAWS = 2000
RANDOM_DRAWS = 200
FIXED_SEED = 20261128


@dataclass(frozen=True)
class Bar:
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
    swap_r: float
    net_r: float
    exit_reason: str


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_manifest_and_clean_tree() -> tuple[str, str]:
    if not MANIFEST_PATH.is_file():
        raise RuntimeError(f"Missing frozen manifest: {MANIFEST_PATH}")
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        expected, rel = s.split(None, 1)
        p = Path(rel.strip())
        if not p.is_absolute():
            p = REPO_ROOT / p
        actual = sha256_file(p)
        if actual != expected:
            raise RuntimeError(f"MANIFEST_v1.3 mismatch for {rel}: expected {expected}, got {actual}")

    st = subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    if st.stdout.strip():
        raise RuntimeError(f"Git working tree is NOT clean before Trial #4:\n{st.stdout}")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
    return commit, sha256_file(MANIFEST_PATH)


def era_costs(year: int) -> tuple[float, float, float, float]:
    """Return (spread_price, slip_per_side_price, comm_rt_price, annual_swap_rate) per J4."""
    if year <= 2007:
        return 0.50, 0.10, 0.07, 0.045
    if year <= 2012:
        return 0.40, 0.10, 0.07, 0.020
    if year <= 2019:
        return 0.25, 0.05, 0.07, 0.025
    if year <= 2021:
        return 0.35, 0.10, 0.07, 0.020
    return 0.25, 0.05, 0.07, 0.055


def rollover_units(entry_ts: datetime, exit_ts: datetime) -> int:
    """Count overnight rollover days crossed, with triple-swap Wednesday convention."""
    d0 = entry_ts.date()
    d1 = exit_ts.date()
    days = (d1 - d0).days
    if days <= 0:
        return 0
    units = 0
    cur_ord = d0.toordinal()
    for step in range(days):
        # Weekday of the evening rollover crossed (0=Mon .. 2=Wed .. 6=Sun)
        wd = datetime.fromordinal(cur_ord + step).weekday()
        if wd == 2:
            units += 3  # Triple-swap Wednesday
        elif wd in (0, 1, 3, 4):
            units += 1
    return units


def load_h1_and_build_h4_d1(start_epoch: int) -> tuple[list[Bar], list[Bar]]:
    actual_sha = sha256_file(H1_CSV)
    if actual_sha != EXPECTED_H1_SHA256:
        raise RuntimeError(f"H1 CSV SHA-256 mismatch: {actual_sha} != {EXPECTED_H1_SHA256}")

    h4_buckets: dict[int, list[tuple[int, float, float, float, float]]] = defaultdict(list)
    d1_buckets: dict[int, list[tuple[int, float, float, float, float]]] = defaultdict(list)

    with H1_CSV.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            ep = int(row["epoch_utc"])
            if ep >= CUTOFF_END_EPOCH:
                raise RuntimeError(f"LOCK VIOLATION: bar epoch {ep} >= 2025-06-20 UTC")
            if ep < start_epoch:
                continue
            o = float(row["bid_open"]); h = float(row["bid_high"])
            l = float(row["bid_low"]); c = float(row["bid_close"])
            h4_k = (ep // 14400) * 14400
            d1_k = (ep // 86400) * 86400
            h4_buckets[h4_k].append((ep, o, h, l, c))
            d1_buckets[d1_k].append((ep, o, h, l, c))

    def _to_bars(buckets: dict[int, list[tuple[int, float, float, float, float]]]) -> list[Bar]:
        out: list[Bar] = []
        for k in sorted(buckets.keys()):
            g = buckets[k]
            g.sort(key=lambda x: x[0])
            out.append(Bar(
                epoch=k,
                ts=datetime.fromtimestamp(k, tz=timezone.utc),
                o=g[0][1],
                h=max(x[2] for x in g),
                l=min(x[3] for x in g),
                c=g[-1][4],
            ))
        return out

    return _to_bars(h4_buckets), _to_bars(d1_buckets)


def compute_atr(bars: list[Bar], period: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(bars)
    trs: list[float] = []
    for i, b in enumerate(bars):
        tr = (b.h - b.l) if i == 0 else max(b.h - b.l, abs(b.h - bars[i - 1].c), abs(b.l - bars[i - 1].c))
        trs.append(tr)
        if i >= period - 1:
            out[i] = sum(trs[i - period + 1 : i + 1]) / period
    return out


def generate_h1_v2_signals(h4: list[Bar], d1: list[Bar], invert_placebo: bool = False) -> list[str]:
    """Causal H1-V2 signals ('BUY', 'SELL', 'HOLD') evaluated at each H4 bar close."""
    d1_epochs = [b.epoch for b in d1]
    d1_closes = [b.c for b in d1]
    h4_h = [b.h for b in h4]
    h4_l = [b.l for b in h4]
    sigs: list[str] = ["HOLD"] * len(h4)

    j = -1
    for i in range(len(h4)):
        ep = h4[i].epoch
        while j + 1 < len(d1_epochs) and d1_epochs[j + 1] + 86400 <= ep:
            j += 1
        if i < DONCHIAN_L or j < D1_LOOKBACK_K:
            continue
        # Rollover guard: do not trigger new entry whose next-bar fill opens at 00:00 UTC (inside 21:00-01:00 rollover)
        if h4[i].ts.hour == 20:
            continue
        d1_ret = d1_closes[j] - d1_closes[j - D1_LOOKBACK_K]
        hi_l = max(h4_h[i - DONCHIAN_L : i])
        lo_l = min(h4_l[i - DONCHIAN_L : i])
        s = "HOLD"
        if h4[i].c > hi_l and d1_ret > 0:
            s = "BUY"
        elif h4[i].c < lo_l and d1_ret < 0:
            s = "SELL"
        if invert_placebo and s != "HOLD":
            s = "SELL" if s == "BUY" else "BUY"
        sigs[i] = s
    return sigs


def simulate_h1_v2(
    h4: list[Bar],
    signals: list[str],
    atr: list[float | None],
    *,
    spread_mult: float = 1.0,
    swap_mult: float = 1.0,
) -> list[Trade]:
    """Causal single-position simulation with J4 synthetic ask, A2 SL-first, and A3 gap rule."""
    trades: list[Trade] = []
    pos: dict | None = None
    pending_entry: tuple[str, float] | None = None
    pending_exit_opp = False
    tid = 0

    def _close(p: dict, exit_bar: Bar, raw_exit_fill: float, reason: str) -> None:
        nonlocal tid
        tid += 1
        _, _, comm_rt, swap_yr = era_costs(p["entry_ts"].year)
        gross_pnl = (raw_exit_fill - p["entry_fill"]) if p["side"] == "BUY" else (p["entry_fill"] - raw_exit_fill)
        ru = rollover_units(p["entry_ts"], exit_bar.ts)
        swap_price = swap_mult * p["entry_fill"] * (swap_yr / 365.0) * ru
        risk = p["initial_risk"]
        gross_r = gross_pnl / risk
        comm_r = comm_rt / risk
        swap_r = swap_price / risk
        net_r = gross_r - comm_r - swap_r
        trades.append(Trade(
            trade_id=tid,
            side=p["side"],
            entry_epoch=p["entry_epoch"],
            exit_epoch=exit_bar.epoch,
            entry_year=p["entry_ts"].year,
            entry_month=p["entry_ts"].month,
            bars_held=p["bars_held"],
            entry_fill=p["entry_fill"],
            exit_fill=raw_exit_fill,
            initial_risk=risk,
            gross_r=gross_r,
            comm_r=comm_r,
            swap_r=swap_r,
            net_r=net_r,
            exit_reason=reason,
        ))

    for i, bar in enumerate(h4):
        sp_base, slip, _, _ = era_costs(bar.ts.year)
        # Rollover sensitivity if bar opens in 22:00-01:00 UTC
        eff_sp = sp_base * spread_mult * (2.0 if (bar.ts.hour >= 22 or bar.ts.hour < 1) else 1.0)
        ask_o = bar.o + eff_sp
        ask_h = bar.h + eff_sp

        # 1. Check unplanned data hole (> 72h gap) on open position (Amendment A3)
        if pos is not None and i > 0 and (bar.epoch - h4[i - 1].epoch) > 72 * 3600:
            if pos["side"] == "BUY":
                raw_exit = min(bar.o, pos["stop"]) - slip
            else:
                raw_exit = max(ask_o, pos["stop"]) + slip
            _close(pos, bar, raw_exit, "GAP_INTERRUPTED")
            pos = None
            pending_exit_opp = False
            pending_entry = None

        # 2. Execute pending opposite-signal exit at bar open
        if pos is not None and pending_exit_opp:
            raw_exit = (bar.o - slip) if pos["side"] == "BUY" else (ask_o + slip)
            _close(pos, bar, raw_exit, "OPPOSITE_SIGNAL")
            pos = None
            pending_exit_opp = False

        # 3. Execute pending entry at bar open (only if flat)
        if pos is None and pending_entry is not None:
            side, sig_atr = pending_entry
            pending_entry = None
            stop_dist = min(MAX_STOP_PRICE, max(MIN_STOP_PRICE, ATR_MULT * sig_atr))
            if side == "BUY":
                efill = ask_o + slip
                stop = efill - stop_dist
            else:
                efill = bar.o - slip
                stop = efill + stop_dist
            pos = {
                "side": side,
                "entry_epoch": bar.epoch,
                "entry_ts": bar.ts,
                "entry_fill": efill,
                "stop": stop,
                "initial_risk": stop_dist,
                "best_price": bar.h if side == "BUY" else bar.l,
                "bars_held": 0,
            }

        # 4. Manage open position on current bar (A2 SL-first, J4 ask-side short stop)
        if pos is not None:
            pos["bars_held"] += 1
            stopped = False
            if pos["side"] == "BUY":
                if bar.l <= pos["stop"]:
                    raw_exit = min(bar.o, pos["stop"]) - slip
                    _close(pos, bar, raw_exit, "STOP_LOSS")
                    pos = None
                    stopped = True
            else:
                if ask_h >= pos["stop"]:
                    raw_exit = max(ask_o, pos["stop"]) + slip
                    _close(pos, bar, raw_exit, "STOP_LOSS")
                    pos = None
                    stopped = True

            # Update monotonic Chandelier trail on closed bar (causal: applies from next bar)
            if not stopped and pos is not None and atr[i] is not None:
                if pos["side"] == "BUY":
                    pos["best_price"] = max(pos["best_price"], bar.h)
                    cand_stop = pos["best_price"] - ATR_MULT * atr[i]
                    if cand_stop > pos["stop"]:
                        pos["stop"] = cand_stop
                else:
                    pos["best_price"] = min(pos["best_price"], bar.l)
                    cand_stop = pos["best_price"] + ATR_MULT * atr[i]
                    if cand_stop < pos["stop"]:
                        pos["stop"] = cand_stop

        # 5. Evaluate signal at bar close for next bar (t+1)
        sig = signals[i]
        if pos is not None:
            if (pos["side"] == "BUY" and sig == "SELL") or (pos["side"] == "SELL" and sig == "BUY"):
                pending_exit_opp = True
        elif sig in ("BUY", "SELL") and atr[i] is not None:
            pending_entry = (sig, atr[i])

    # Close any still-open trade at final bar close (calendar end of Primary Window)
    if pos is not None:
        last = h4[-1]
        sp_base, slip, _, _ = era_costs(last.ts.year)
        eff_sp = sp_base * spread_mult
        raw_exit = (last.c - slip) if pos["side"] == "BUY" else (last.c + eff_sp + slip)
        _close(pos, last, raw_exit, "END_OF_WINDOW")

    return trades


def compute_full_metrics(trades: list[Trade], start_year: int = 2005, end_year: int = 2025, end_month: int = 6) -> dict:
    n = len(trades)
    if n == 0:
        return {"trade_count": 0}

    rs = [t.net_r for t in trades]
    mean_r = sum(rs) / n
    std_r = math.sqrt(sum((x - mean_r) ** 2 for x in rs) / (n - 1)) if n > 1 else 0.0
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x < 0]
    gross_w = sum(wins)
    gross_l = abs(sum(losses))
    pf = gross_w / gross_l if gross_l > 0 else 999.99

    # Equity curve & max DD at 0.5% estimated risk per R
    eq = 100.0; pk = 100.0; max_dd = 0.0
    for r in rs:
        eq += r * EST_RISK_PER_R_PCT
        if eq > pk:
            pk = eq
        max_dd = max(max_dd, pk - eq)

    # Calendar-month block bootstrap across ALL calendar months in window (B=2000, fixed seed)
    all_months: list[tuple[int, int]] = []
    for y in range(start_year, end_year + 1):
        m_hi = end_month if y == end_year else 12
        for m in range(1, m_hi + 1):
            all_months.append((y, m))
    m_to_idx = {ym: idx for idx, ym in enumerate(all_months)}
    n_months = len(all_months)
    m_sums = np.zeros(n_months, dtype=np.float64)
    m_cnts = np.zeros(n_months, dtype=np.int64)
    for t in trades:
        idx = m_to_idx.get((t.entry_year, t.entry_month))
        if idx is not None:
            m_sums[idx] += t.net_r
            m_cnts[idx] += 1

    rng = np.random.default_rng(FIXED_SEED)
    b_idx = rng.integers(0, n_months, size=(BOOTSTRAP_DRAWS, n_months))
    tot_s = m_sums[b_idx].sum(axis=1)
    tot_c = m_cnts[b_idx].sum(axis=1)
    b_means = np.where(tot_c > 0, tot_s / np.maximum(tot_c, 1), 0.0)
    b_means.sort()
    m_ci_lo = float(b_means[int(0.025 * BOOTSTRAP_DRAWS)])
    m_ci_hi = float(b_means[int(0.975 * BOOTSTRAP_DRAWS)])

    # Plain trade bootstrap sensitivity
    arr = np.array(rs, dtype=np.float64)
    p_idx = rng.integers(0, n, size=(BOOTSTRAP_DRAWS, n))
    p_means = arr[p_idx].mean(axis=1)
    p_means.sort()
    p_ci_lo = float(p_means[int(0.025 * BOOTSTRAP_DRAWS)])
    p_ci_hi = float(p_means[int(0.975 * BOOTSTRAP_DRAWS)])

    # Lag-1 autocorrelation of realized trades
    if n > 2 and std_r > 0:
        num = sum((rs[k] - mean_r) * (rs[k - 1] - mean_r) for k in range(1, n))
        den = sum((x - mean_r) ** 2 for x in rs)
        rho1 = num / den if den > 0 else 0.0
    else:
        rho1 = 0.0

    # Yearly, monthly, and sub-era breakdowns
    by_year: dict[int, float] = defaultdict(float)
    by_year_cnt: dict[int, int] = defaultdict(int)
    by_month: dict[tuple[int, int], float] = defaultdict(float)
    for t in trades:
        by_year[t.entry_year] += t.net_r
        by_year_cnt[t.entry_year] += 1
        by_month[(t.entry_year, t.entry_month)] += t.net_r

    full_years = list(range(2005, 2025))
    pos_full_years = sum(1 for y in full_years if by_year.get(y, 0.0) > 0.0)
    total_net_r = sum(rs)
    years_span = (CUTOFF_END_EPOCH - PRIMARY_START_EPOCH) / (365.25 * 86400) if start_year == 2005 else 21.02
    ann_net_r = total_net_r / years_span

    sub_eras = {
        "2005-2011": [t for t in trades if 2005 <= t.entry_year <= 2011],
        "2012-2018": [t for t in trades if 2012 <= t.entry_year <= 2018],
        "2019-2025-06": [t for t in trades if t.entry_year >= 2019],
    }
    sub_era_summary = {
        k: {
            "trades": len(v),
            "total_net_r": round(sum(x.net_r for x in v), 3),
            "mean_net_r": round(sum(x.net_r for x in v) / len(v), 4) if v else 0.0,
            "total_swap_r": round(sum(x.swap_r for x in v), 3),
        }
        for k, v in sub_eras.items()
    }
    pos_sub_eras = sum(1 for v in sub_era_summary.values() if v["total_net_r"] > 0.0)
    min_sub_era_r = min(v["total_net_r"] for v in sub_era_summary.values())

    max_year_share = round(100.0 * max(by_year.values()) / total_net_r, 2) if total_net_r > 0 else None
    max_month_share = round(100.0 * max(by_month.values()) / total_net_r, 2) if total_net_r > 0 else None
    best_year = max(by_year.items(), key=lambda kv: kv[1])[0] if by_year else None

    # Leave-best-year-out sensitivity (K7 declared consequence)
    lbyo_trades = [t for t in trades if t.entry_year != best_year]
    lbyo_net_r = sum(t.net_r for t in lbyo_trades) / len(lbyo_trades) if lbyo_trades else 0.0
    # Month-block CI for leave-best-year-out
    lbyo_m_sums = np.zeros(n_months, dtype=np.float64)
    lbyo_m_cnts = np.zeros(n_months, dtype=np.int64)
    for t in lbyo_trades:
        idx = m_to_idx.get((t.entry_year, t.entry_month))
        if idx is not None:
            lbyo_m_sums[idx] += t.net_r
            lbyo_m_cnts[idx] += 1
    lbyo_means = np.where(lbyo_m_cnts[b_idx].sum(axis=1) > 0, lbyo_m_sums[b_idx].sum(axis=1) / np.maximum(lbyo_m_cnts[b_idx].sum(axis=1), 1), 0.0)
    lbyo_means.sort()
    lbyo_ci_lo = float(lbyo_means[int(0.025 * BOOTSTRAP_DRAWS)])

    sharpe_tr = mean_r / std_r if std_r > 0 else 0.0
    dsr_4 = deflated_sharpe_probability(sharpe_tr, n, n_trials=4)

    return {
        "conditional_label": "CONDITIONAL (J4 bid-only era spread + ESTIMATE_UNVERIFIED commission & swap; demo-server history)",
        "trade_count": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(100.0 * len(wins) / n, 2),
        "avg_win_r": round(gross_w / len(wins), 4) if wins else 0.0,
        "avg_loss_r": round(gross_l / len(losses), 4) if losses else 0.0,
        "avg_win_to_loss": round((gross_w / len(wins)) / (gross_l / len(losses)), 4) if (wins and losses) else 0.0,
        "total_net_r": round(total_net_r, 3),
        "annualized_net_r": round(ann_net_r, 3),
        "net_expectancy_r": round(mean_r, 4),
        "realized_sigma_r": round(std_r, 4),
        "realized_lag1_rho": round(rho1, 4),
        "month_block_ci95_low_r": round(m_ci_lo, 4),
        "month_block_ci95_high_r": round(m_ci_hi, 4),
        "plain_ci95_low_r": round(p_ci_lo, 4),
        "plain_ci95_high_r": round(p_ci_hi, 4),
        "profit_factor": round(pf, 4),
        "estimated_max_dd_pct": round(max_dd, 2),
        "median_stop_points": round(median([t.initial_risk * 100.0 for t in trades]), 1),
        "median_bars_held_h4": round(median([t.bars_held for t in trades]), 1),
        "total_comm_r": round(sum(t.comm_r for t in trades), 3),
        "total_swap_r": round(sum(t.swap_r for t in trades), 3),
        "gap_interrupted_count": sum(1 for t in trades if t.exit_reason == "GAP_INTERRUPTED"),
        "sharpe_per_trade": round(sharpe_tr, 4),
        "dsr_prob_n4_upper_bound": round(dsr_4, 4),
        "trials_counted": 4,
        "prior_trials": "unknown",
        "positive_full_years_2005_2024": f"{pos_full_years}/20",
        "positive_full_years_count": pos_full_years,
        "sub_eras": sub_era_summary,
        "positive_sub_eras_count": pos_sub_eras,
        "min_sub_era_net_r": round(min_sub_era_r, 3),
        "max_single_year_share_pct": max_year_share,
        "max_single_month_share_pct": max_month_share,
        "best_year": best_year,
        "leave_best_year_out_net_r": round(lbyo_net_r, 4),
        "leave_best_year_out_ci95_low_r": round(lbyo_ci_lo, 4),
        "yearly_net_r": {str(y): {"trades": by_year_cnt.get(y, 0), "net_r": round(by_year.get(y, 0.0), 3)} for y in sorted(set(by_year.keys()) | set(full_years))},
    }


def evaluate_controls_and_benchmarks(h4: list[Bar], trades: list[Trade], atr: list[float | None]) -> dict:
    """K7: Matched random-entry control (200 draws), time-in-market buy-and-hold, Long/Short split."""
    # Map epoch -> index in h4
    ep_to_idx = {b.epoch: idx for idx, b in enumerate(h4)}
    by_year_indices: dict[int, list[int]] = defaultdict(list)
    for idx, b in enumerate(h4):
        if idx >= DONCHIAN_L and atr[idx] is not None:
            by_year_indices[b.ts.year].append(idx)

    # 1. Matched random-entry control (200 draws: exact side, holding bars, calendar year, J4 1x spread + 1x swap)
    rng = random.Random(FIXED_SEED)
    draw_means: list[float] = []
    for _ in range(RANDOM_DRAWS):
        rs = []
        for t in trades:
            cands = by_year_indices.get(t.entry_year)
            if not cands:
                continue
            ei = cands[rng.randrange(len(cands))]
            xi = min(len(h4) - 1, ei + max(1, t.bars_held))
            eb = h4[ei]; xb = h4[xi]
            sp, slip, comm, swap_yr = era_costs(eb.ts.year)
            risk = t.initial_risk
            if t.side == "BUY":
                ef = eb.o + sp + slip
                xf = xb.c - slip
                gp = xf - ef
            else:
                ef = eb.o - slip
                xf = xb.c + sp + slip
                gp = ef - xf
            ru = rollover_units(eb.ts, xb.ts)
            sw = ef * (swap_yr / 365.0) * ru
            rs.append((gp - comm - sw) / risk)
        draw_means.append(sum(rs) / len(rs) if rs else 0.0)
    draw_means.sort()
    rand_mean = sum(draw_means) / len(draw_means)
    rand_p95 = draw_means[int(0.95 * len(draw_means))]

    # 2. Time-in-market-matched Buy-and-Hold benchmark (same entry->exit windows, always LONG, J4 1x spread + 1x swap)
    bh_rs = []
    for t in trades:
        ei = ep_to_idx.get(t.entry_epoch)
        xi = ep_to_idx.get(t.exit_epoch)
        if ei is None or xi is None:
            continue
        eb = h4[ei]; xb = h4[xi]
        sp, slip, comm, swap_yr = era_costs(eb.ts.year)
        ef = eb.o + sp + slip
        xf = xb.c - slip
        ru = rollover_units(eb.ts, xb.ts)
        sw = ef * (swap_yr / 365.0) * ru
        bh_rs.append((xf - ef - comm - sw) / t.initial_risk)
    bh_mean_r = sum(bh_rs) / len(bh_rs) if bh_rs else 0.0
    bh_total_r = sum(bh_rs)
    time_in_market_pct = round(100.0 * sum(t.bars_held for t in trades) / len(h4), 2)
    cont_bh_return_pct = round(100.0 * (h4[-1].c / h4[0].o - 1.0), 2)

    # 3. Long vs Short split
    buy_trades = [t for t in trades if t.side == "BUY"]
    sell_trades = [t for t in trades if t.side == "SELL"]
    buy_m = compute_full_metrics(buy_trades) if buy_trades else {"trade_count": 0}
    sell_m = compute_full_metrics(sell_trades) if sell_trades else {"trade_count": 0}

    return {
        "matched_random_control_200_draws": {
            "mean_net_r": round(rand_mean, 4),
            "p95_net_r": round(rand_p95, 4),
        },
        "time_in_market_buy_and_hold": {
            "time_in_market_pct": time_in_market_pct,
            "matched_window_long_net_expectancy_r": round(bh_mean_r, 4),
            "matched_window_long_total_net_r": round(bh_total_r, 3),
            "continuous_2005_2025_spot_return_pct": cont_bh_return_pct,
        },
        "side_split": {
            "BUY": {
                "trades": buy_m.get("trade_count", 0),
                "net_expectancy_r": buy_m.get("net_expectancy_r"),
                "month_block_ci95": [buy_m.get("month_block_ci95_low_r"), buy_m.get("month_block_ci95_high_r")],
                "profit_factor": buy_m.get("profit_factor"),
                "win_rate_pct": buy_m.get("win_rate_pct"),
                "total_swap_r": buy_m.get("total_swap_r"),
            },
            "SELL": {
                "trades": sell_m.get("trade_count", 0),
                "net_expectancy_r": sell_m.get("net_expectancy_r"),
                "month_block_ci95": [sell_m.get("month_block_ci95_low_r"), sell_m.get("month_block_ci95_high_r")],
                "profit_factor": sell_m.get("profit_factor"),
                "win_rate_pct": sell_m.get("win_rate_pct"),
                "total_swap_r": sell_m.get("total_swap_r"),
            },
        },
    }


def evaluate_gates(primary_m: dict, controls: dict, placebo_m: dict, stress_2x_sp: dict, stress_2x_sw: dict) -> tuple[str, dict]:
    n = primary_m["trade_count"]
    ci_lo = primary_m["month_block_ci95_low_r"]
    ci_hi = primary_m["month_block_ci95_high_r"]
    net_r = primary_m["net_expectancy_r"]
    rand_p95 = controls["matched_random_control_200_draws"]["p95_net_r"]
    plac_r = placebo_m["net_expectancy_r"]
    sp2_r = stress_2x_sp["net_expectancy_r"]
    sw2_r = stress_2x_sw["net_expectancy_r"]
    pos_yrs = primary_m["positive_full_years_count"]
    pos_sub = primary_m["positive_sub_eras_count"]
    min_sub = primary_m["min_sub_era_net_r"]
    max_yr_share = primary_m["max_single_year_share_pct"]
    lbyo_r = primary_m["leave_best_year_out_net_r"]

    g_n = n >= 300
    g_ci = ci_lo > 0.0
    g_rand = net_r > rand_p95
    g_plac = net_r > plac_r
    g_sp2 = sp2_r > 0.0
    g_sw2 = sw2_r > 0.0
    g_cons = (pos_yrs >= 10) and (pos_sub >= 2) and (min_sub >= -15.0)
    g_conc = True if (max_yr_share is None or max_yr_share <= 35.0) else (lbyo_r > 0.0)

    gates = {
        "realized_trades_ge_300": {"pass": g_n, "value": n, "threshold": ">= 300"},
        "month_block_ci95_low_gt_0": {"pass": g_ci, "value": [ci_lo, ci_hi], "threshold": "low > 0.0"},
        "beats_matched_random_p95": {"pass": g_rand, "value": net_r, "threshold": f"> {rand_p95}"},
        "beats_direction_placebo": {"pass": g_plac, "value": net_r, "threshold": f"> {plac_r}"},
        "stress_2x_spread_gt_0": {"pass": g_sp2, "value": sp2_r, "threshold": "> 0.0"},
        "stress_2x_swap_gt_0": {"pass": g_sw2, "value": sw2_r, "threshold": "> 0.0"},
        "consistency_10of20_yrs_and_2of3_suberas": {
            "pass": g_cons,
            "value": f"{pos_yrs}/20 yrs, {pos_sub}/3 sub-eras, min_sub={min_sub}R",
            "threshold": ">=10/20 yrs, >=2/3 sub-eras, min>=-15R",
        },
        "concentration_leave_best_year_out": {
            "pass": g_conc,
            "value": f"max_yr={max_yr_share}%, lbyo_net_r={lbyo_r}",
            "threshold": "max_yr<=35% or lbyo_net_r>0",
        },
    }

    # Strict L3/K5/K7 verdict logic
    if not g_n:
        verdict = "INCONCLUSIVE (INSUFFICIENT REALIZED SAMPLE < 300)"
    elif not g_ci:
        verdict = "INCONCLUSIVE (95% CI INCLUDES 0)" if ci_hi > 0.0 else "NO EDGE FOUND (95% CI <= 0)"
    elif all([g_n, g_ci, g_rand, g_plac, g_sp2, g_sw2, g_cons]) and not g_conc:
        verdict = "INCONCLUSIVE (SINGLE-YEAR DEPENDENT)"
    elif all([g_n, g_ci, g_rand, g_plac, g_sp2, g_sw2, g_cons, g_conc]):
        verdict = "PASS (CONCENTRATED — DIAGNOSTIC FLAGGED)" if (max_yr_share and max_yr_share > 35.0) else "PASS"
    else:
        verdict = "FAIL / NO EDGE FOUND"

    return verdict, gates


def main() -> int:
    git_commit, manifest_sha = verify_manifest_and_clean_tree()

    # Load Primary Window (2005-01-01 -> 2025-06-19)
    h4, d1 = load_h1_and_build_h4_d1(PRIMARY_START_EPOCH)
    atr = compute_atr(h4, ATR_PERIOD)
    sigs = generate_h1_v2_signals(h4, d1, invert_placebo=False)
    placebo_sigs = generate_h1_v2_signals(h4, d1, invert_placebo=True)

    # Primary & stress simulations
    tr_1x = simulate_h1_v2(h4, sigs, atr, spread_mult=1.0, swap_mult=1.0)
    tr_2x_sp = simulate_h1_v2(h4, sigs, atr, spread_mult=2.0, swap_mult=1.0)
    tr_2x_sw = simulate_h1_v2(h4, sigs, atr, spread_mult=1.0, swap_mult=2.0)
    tr_2x_both = simulate_h1_v2(h4, sigs, atr, spread_mult=2.0, swap_mult=2.0)
    tr_placebo = simulate_h1_v2(h4, placebo_sigs, atr, spread_mult=1.0, swap_mult=1.0)

    m_1x = compute_full_metrics(tr_1x)
    m_2x_sp = compute_full_metrics(tr_2x_sp)
    m_2x_sw = compute_full_metrics(tr_2x_sw)
    m_2x_both = compute_full_metrics(tr_2x_both)
    m_placebo = compute_full_metrics(tr_placebo)
    controls = evaluate_controls_and_benchmarks(h4, tr_1x, atr)
    verdict, gates = evaluate_gates(m_1x, controls, m_placebo, m_2x_sp, m_2x_sw)

    # Non-gating 2004 sensitivity (2004-06-11 -> 2025-06-19)
    h4_04, d1_04 = load_h1_and_build_h4_d1(0)
    atr_04 = compute_atr(h4_04, ATR_PERIOD)
    sigs_04 = generate_h1_v2_signals(h4_04, d1_04, invert_placebo=False)
    tr_04 = simulate_h1_v2(h4_04, sigs_04, atr_04, spread_mult=1.0, swap_mult=1.0)
    m_04 = compute_full_metrics(tr_04, start_year=2004)

    cfg_str = json.dumps({
        "strategy_id": "v13_h1_v2_h4_tsmom",
        "donchian_l": DONCHIAN_L,
        "d1_lookback_k": D1_LOOKBACK_K,
        "atr_period": ATR_PERIOD,
        "atr_mult": ATR_MULT,
    }, sort_keys=True)
    cfg_sha = hashlib.sha256(cfg_str.encode()).hexdigest()

    # Append Trial #4 to trials_ledger.jsonl
    trial_id = append_trial(
        LEDGER_PATH,
        protocol_sha256=sha256_file(PROTOCOL_PATH),
        dataset_sha256=EXPECTED_H1_SHA256,
        strategy_id="v13_h1_v2_h4_tsmom",
        config_sha256=cfg_sha,
        partition="training_extended_2005_20250619",
        cost_tier_points=25,
        seed=FIXED_SEED,
        metrics_summary={
            "verdict": verdict,
            "trade_count": m_1x["trade_count"],
            "net_expectancy_r": m_1x["net_expectancy_r"],
            "annualized_net_r": m_1x["annualized_net_r"],
            "month_block_ci95": [m_1x["month_block_ci95_low_r"], m_1x["month_block_ci95_high_r"]],
            "profit_factor": m_1x["profit_factor"],
            "dsr_prob_n4": m_1x["dsr_prob_n4_upper_bound"],
        },
    )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "trial_id": trial_id,
        "trials_budget": "4 of 41",
        "strategy_id": "v13_h1_v2_h4_tsmom",
        "verdict": verdict,
        "git_commit": git_commit,
        "manifest_sha256": manifest_sha,
        "h1_dataset_sha256": EXPECTED_H1_SHA256,
        "validation_touched": False,
        "oos_touched": False,
        "gates": gates,
        "primary_1x_spread_1x_swap": m_1x,
        "stress_2x_spread_1x_swap": {k: m_2x_sp[k] for k in ("trade_count", "net_expectancy_r", "annualized_net_r", "month_block_ci95_low_r", "month_block_ci95_high_r", "profit_factor", "estimated_max_dd_pct")},
        "stress_1x_spread_2x_swap": {k: m_2x_sw[k] for k in ("trade_count", "net_expectancy_r", "annualized_net_r", "month_block_ci95_low_r", "month_block_ci95_high_r", "profit_factor", "estimated_max_dd_pct")},
        "stress_2x_spread_2x_swap": {k: m_2x_both[k] for k in ("trade_count", "net_expectancy_r", "annualized_net_r", "month_block_ci95_low_r", "month_block_ci95_high_r", "profit_factor", "estimated_max_dd_pct")},
        "direction_placebo_1x": {k: m_placebo[k] for k in ("trade_count", "net_expectancy_r", "annualized_net_r", "month_block_ci95_low_r", "month_block_ci95_high_r", "profit_factor")},
        "controls_and_benchmarks": controls,
        "sensitivity_with_2004": {k: m_04[k] for k in ("trade_count", "net_expectancy_r", "annualized_net_r", "month_block_ci95_low_r", "month_block_ci95_high_r", "profit_factor")},
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }

    rep_json = OUT_DIR / "trial4_h1_v2_report.json"
    rep_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Summary CSV
    rep_csv = OUT_DIR / "trial4_h1_v2_summary.csv"
    with rep_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tier", "trades", "net_exp_r", "ann_net_r", "m_ci95_lo", "m_ci95_hi", "pf", "max_dd_pct"])
        for tname, mm in (
            ("primary_1x_sp_1x_sw", m_1x),
            ("stress_2x_sp_1x_sw", m_2x_sp),
            ("stress_1x_sp_2x_sw", m_2x_sw),
            ("stress_2x_sp_2x_sw", m_2x_both),
            ("direction_placebo", m_placebo),
            ("sensitivity_with_2004", m_04),
        ):
            w.writerow([tname, mm["trade_count"], mm["net_expectancy_r"], mm["annualized_net_r"], mm["month_block_ci95_low_r"], mm["month_block_ci95_high_r"], mm["profit_factor"], mm.get("estimated_max_dd_pct", "")])

    sums = OUT_DIR / "SHA256SUMS.txt"
    sums.write_text(
        f"{sha256_file(rep_json)}  trial4_h1_v2_report.json\n"
        f"{sha256_file(rep_csv)}  trial4_h1_v2_summary.csv\n",
        encoding="utf-8",
    )

    print(f"=== PROTOCOL v1.3 TRIAL #{trial_id} OF 41 (H1-V2) COMPLETE ===")
    print(f"VERDICT: {verdict}")
    print(f"Primary (1x sp, 1x sw): N={m_1x['trade_count']}, Net={m_1x['net_expectancy_r']:+.4f}R/tr ({m_1x['annualized_net_r']:+.2f}R/yr), "
          f"Month-Block 95% CI=[{m_1x['month_block_ci95_low_r']:+.4f}, {m_1x['month_block_ci95_high_r']:+.4f}], PF={m_1x['profit_factor']:.4f}, "
          f"DD={m_1x['estimated_max_dd_pct']}%, sigma={m_1x['realized_sigma_r']:.3f}, rho1={m_1x['realized_lag1_rho']:+.3f}, DSR(N=4)={m_1x['dsr_prob_n4_upper_bound']:.4f}")
    print("GATES:")
    for gk, gv in gates.items():
        print(f"  [{'PASS' if gv['pass'] else 'FAIL'}] {gk:42s} | val={gv['value']} | req={gv['threshold']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
