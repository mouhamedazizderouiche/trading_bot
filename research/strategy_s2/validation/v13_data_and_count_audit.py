"""H1 / H3 / H5: Dukascopy Data Audit, MT5 Overlap Audit, Count-Only Audit & Analytic Power Comparison.

STRICT RULES:
  - ZERO P&L, ZERO returns, ZERO price-outcome analysis, ZERO trials consumed.
  - ZERO Validation (2026-04-01+) or OOS (2026-08-01+) access.
  - Overlap audit runs strictly on 2025-06-20 -> 2025-12-31 (inside Training_Legacy_S2_v1).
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
from statistics import median

from research.strategy_s2.types import SymbolSpec

REPO_ROOT = Path(__file__).resolve().parents[3]
DUKA_DIR = Path(r"C:\xau-trading-data\dukascopy_xauusd")
TRAIN_CSV = DUKA_DIR / "xauusd_h1_dukascopy_20160101_20250620_utc.csv"
OVERLAP_CSV = DUKA_DIR / "xauusd_h1_dukascopy_overlap_20250620_20251231_utc.csv"
MT5_M5_CSV = Path(r"C:\xau-trading-data\XAUUSD_M5_raw.csv")
OUT_DIR = REPO_ROOT / "results" / "s2" / "v13_data_and_count_audit"

SEL_END_EPOCH = int(datetime(2022, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
TRAIN_START_EPOCH = int(datetime(2016, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
TRAIN_END_EPOCH = int(datetime(2025, 6, 20, 0, 0, tzinfo=timezone.utc).timestamp())
OVERLAP_END_EPOCH = int(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())

YEARS_SEL = (SEL_END_EPOCH - TRAIN_START_EPOCH) / (365.25 * 86400)   # ~6.00 yrs
YEARS_CONF = (TRAIN_END_EPOCH - SEL_END_EPOCH) / (365.25 * 86400)    # ~3.47 yrs
YEARS_FULL = (TRAIN_END_EPOCH - TRAIN_START_EPOCH) / (365.25 * 86400) # ~9.47 yrs

SIGMA_R = 1.30  # From F1/G1 realistic return dispersion
TARGET_ANNUAL_R = 5.0  # H5: >= +5R net per year


@dataclass(frozen=True)
class H1Bar:
    epoch: int
    ts: datetime
    bo: float
    bh: float
    bl: float
    bc: float
    ao: float
    ah: float
    al: float
    ac: float
    sp_open_pts: float
    sp_close_pts: float


def _quantile(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(q * (len(s) - 1))))
    return s[idx]


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    # Acklam / binary search inverse normal CDF (exact to 1e-10)
    lo, hi = -8.0, 8.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def load_duka_h1(path: Path) -> list[H1Bar]:
    bars: list[H1Bar] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            ep = int(row["epoch_sec"])
            bars.append(
                H1Bar(
                    epoch=ep,
                    ts=datetime.fromtimestamp(ep, tz=timezone.utc),
                    bo=float(row["bid_open"]),
                    bh=float(row["bid_high"]),
                    bl=float(row["bid_low"]),
                    bc=float(row["bid_close"]),
                    ao=float(row["ask_open"]),
                    ah=float(row["ask_high"]),
                    al=float(row["ask_low"]),
                    ac=float(row["ask_close"]),
                    sp_open_pts=float(row["spread_open_pts"]),
                    sp_close_pts=float(row["spread_close_pts"]),
                )
            )
    return bars


def audit_dukascopy_data(bars: list[H1Bar]) -> dict:
    # A1 point-size assertion
    spec = SymbolSpec(symbol="XAUUSD", point_size=Decimal("0.01"), digits=2, contract_size=Decimal("100"))
    assert spec.point_size == Decimal("0.01")

    non_mono = 0
    invalid_ohlc = 0
    inverted_spread = 0
    gap_normal_1h = 0
    gap_rollover_2h = 0
    gap_weekend = 0
    gap_other = 0
    winter_rollover_hours: dict[int, int] = defaultdict(int)
    summer_rollover_hours: dict[int, int] = defaultdict(int)
    spreads_by_era: dict[str, list[float]] = defaultdict(list)

    for i, b in enumerate(bars):
        if b.bl > min(b.bo, b.bc) + 1e-9 or b.bh < max(b.bo, b.bc) - 1e-9:
            invalid_ohlc += 1
        if b.ao < b.bo - 1e-9 or b.ac < b.bc - 1e-9:
            inverted_spread += 1

        yr = b.ts.year
        era = (
            "2016-2019" if yr <= 2019 else
            "2020-2021" if yr <= 2021 else
            "2022-2023" if yr <= 2023 else
            "2024-2025"
        )
        spreads_by_era[era].append(b.sp_open_pts)

        if i > 0:
            dt = b.epoch - bars[i - 1].epoch
            if dt <= 0:
                non_mono += 1
            elif dt == 3600:
                gap_normal_1h += 1
            elif dt == 7200 and bars[i - 1].ts.hour in (20, 21, 22):
                gap_rollover_2h += 1
                m = bars[i - 1].ts.month
                if m in (1, 2, 12):
                    winter_rollover_hours[bars[i - 1].ts.hour] += 1
                elif m in (6, 7, 8):
                    summer_rollover_hours[bars[i - 1].ts.hour] += 1
            elif 44 * 3600 <= dt <= 56 * 3600 and bars[i - 1].ts.weekday() == 4:
                gap_weekend += 1
            else:
                gap_other += 1

    era_spreads = {
        era: {
            "bars": len(vals),
            "p50_pts": round(_quantile(vals, 0.50), 1),
            "p75_pts": round(_quantile(vals, 0.75), 1),
            "p90_pts": round(_quantile(vals, 0.90), 1),
        }
        for era, vals in sorted(spreads_by_era.items())
    }

    return {
        "point_size_asserted": str(spec.point_size),
        "bar_count": len(bars),
        "start_utc": bars[0].ts.isoformat(),
        "end_utc": bars[-1].ts.isoformat(),
        "non_monotonic_count": non_mono,
        "invalid_ohlc_count": invalid_ohlc,
        "inverted_spread_count": inverted_spread,
        "gaps": {
            "normal_1h": gap_normal_1h,
            "scheduled_daily_rollover_2h": gap_rollover_2h,
            "scheduled_weekend": gap_weekend,
            "holiday_or_other": gap_other,
        },
        "dst_rollover_last_bar_hour_utc": {
            "winter_dec_jan_feb": dict(sorted(winter_rollover_hours.items())),
            "summer_jun_jul_aug": dict(sorted(summer_rollover_hours.items())),
        },
        "era_spread_open_pts": era_spreads,
        "schema_pass": non_mono == 0 and invalid_ohlc == 0,
    }


def _atr14(highs: list[float], lows: list[float], closes: list[float]) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    trs: list[float] = []
    for i in range(len(closes)):
        if i == 0:
            tr = highs[i] - lows[i]
        else:
            tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        trs.append(tr)
        if i >= 13:
            out[i] = sum(trs[i - 13 : i + 1]) / 14.0
    return out


def audit_overlap_vs_mt5(duka_overlap: list[H1Bar]) -> dict:
    # Load ONLY [2025-06-20, 2026-01-01) from MT5_M5_CSV (strictly inside Training_Legacy_S2_v1)
    mt5_h1_buckets: dict[int, list[tuple[int, float, float, float, float]]] = defaultdict(list)
    with MT5_M5_CSV.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            ep = int(row["time_epoch"])
            if ep < TRAIN_END_EPOCH or ep >= OVERLAP_END_EPOCH:
                continue
            h1_ep = (ep // 3600) * 3600
            mt5_h1_buckets[h1_ep].append(
                (ep, float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"]))
            )

    mt5_h1: dict[int, tuple[float, float, float, float, int]] = {}
    for h1_ep, items in mt5_h1_buckets.items():
        items.sort(key=lambda x: x[0])
        mt5_h1[h1_ep] = (
            items[0][1],
            max(x[2] for x in items),
            min(x[3] for x in items),
            items[-1][4],
            len(items),
        )

    duka_map = {b.epoch: b for b in duka_overlap}
    common = sorted(ep for ep in set(duka_map.keys()) & set(mt5_h1.keys()) if mt5_h1[ep][4] >= 10)

    diff_o: list[float] = []
    diff_h: list[float] = []
    diff_l: list[float] = []
    diff_c: list[float] = []
    duka_h, duka_l, duka_c = [], [], []
    mt5_h, mt5_l, mt5_c = [], [], []

    for ep in common:
        db = duka_map[ep]
        mo, mh, ml, mc, _ = mt5_h1[ep]
        diff_o.append(abs(db.bo - mo) * 100.0)
        diff_h.append(abs(db.bh - mh) * 100.0)
        diff_l.append(abs(db.bl - ml) * 100.0)
        diff_c.append(abs(db.bc - mc) * 100.0)
        duka_h.append(db.bh); duka_l.append(db.bl); duka_c.append(db.bc)
        mt5_h.append(mh); mt5_l.append(ml); mt5_c.append(mc)

    datr = _atr14(duka_h, duka_l, duka_c)
    matr = _atr14(mt5_h, mt5_l, mt5_c)
    atr_ratios = [d / m for d, m in zip(datr, matr) if d is not None and m is not None and m > 0]

    med_c = round(_quantile(diff_c, 0.50), 1)
    p95_c = round(_quantile(diff_c, 0.95), 1)
    p99_c = round(_quantile(diff_c, 0.99), 1)
    med_atr_ratio = round(median(atr_ratios), 4) if atr_ratios else 0.0

    passed = (med_c <= 30.0) and (p95_c <= 100.0) and (0.90 <= med_atr_ratio <= 1.10)
    status = "PASS" if passed else "FAIL -> FEED-SENSITIVE"

    return {
        "overlap_window_utc": "2025-06-20T00:00:00Z -> 2025-12-31T23:59:59Z (Training_Legacy_S2_v1 only; 0 Validation/OOS)",
        "dukascopy_h1_bars": len(duka_overlap),
        "mt5_h1_bars": len(mt5_h1),
        "matched_full_h1_bars": len(common),
        "abs_diff_pts": {
            "open": {"median": round(_quantile(diff_o, 0.50), 1), "p95": round(_quantile(diff_o, 0.95), 1), "p99": round(_quantile(diff_o, 0.99), 1)},
            "high": {"median": round(_quantile(diff_h, 0.50), 1), "p95": round(_quantile(diff_h, 0.95), 1), "p99": round(_quantile(diff_h, 0.99), 1)},
            "low": {"median": round(_quantile(diff_l, 0.50), 1), "p95": round(_quantile(diff_l, 0.95), 1), "p99": round(_quantile(diff_l, 0.99), 1)},
            "close": {"median": med_c, "p95": p95_c, "p99": p99_c},
        },
        "atr14_ratio_duka_over_mt5": {
            "median": med_atr_ratio,
            "p05": round(_quantile(atr_ratios, 0.05), 4),
            "p95": round(_quantile(atr_ratios, 0.95), 4),
        },
        "overlap_duka_spread_open_pts": {
            "p50": round(_quantile([b.sp_open_pts for b in duka_overlap], 0.50), 1),
            "p75": round(_quantile([b.sp_open_pts for b in duka_overlap], 0.75), 1),
            "p90": round(_quantile([b.sp_open_pts for b in duka_overlap], 0.90), 1),
        },
        "criteria": {"median_close_le_30pts": med_c <= 30.0, "p95_close_le_100pts": p95_c <= 100.0, "atr_ratio_in_0.90_1.10": 0.90 <= med_atr_ratio <= 1.10},
        "verdict": status,
    }


def _resample_h1_to_bucket(bars: list[H1Bar], bucket_sec: int) -> list[tuple[int, float, float, float, float]]:
    buckets: dict[int, list[H1Bar]] = defaultdict(list)
    for b in bars:
        k = (b.epoch // bucket_sec) * bucket_sec
        buckets[k].append(b)
    out = []
    for k in sorted(buckets.keys()):
        grp = buckets[k]
        out.append((k, grp[0].bo, max(x.bh for x in grp), min(x.bl for x in grp), grp[-1].bc))
    return out


def _adx14(highs: list[float], lows: list[float], closes: list[float]) -> list[float | None]:
    n = len(closes)
    out: list[float | None] = [None] * n
    if n < 30:
        return out
    tr_l, pdm_l, mdm_l = [], [], []
    for i in range(1, n):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        up = highs[i] - highs[i - 1]
        dn = lows[i - 1] - lows[i]
        pdm = up if (up > dn and up > 0) else 0.0
        mdm = dn if (dn > up and dn > 0) else 0.0
        tr_l.append(tr); pdm_l.append(pdm); mdm_l.append(mdm)
    atr = sum(tr_l[:14])
    pdm_s = sum(pdm_l[:14])
    mdm_s = sum(mdm_l[:14])
    dxs: list[float] = []
    for i in range(14, len(tr_l)):
        atr = atr - atr / 14.0 + tr_l[i]
        pdm_s = pdm_s - pdm_s / 14.0 + pdm_l[i]
        mdm_s = mdm_s - mdm_s / 14.0 + mdm_l[i]
        pdi = 100.0 * pdm_s / atr if atr > 0 else 0.0
        mdi = 100.0 * mdm_s / atr if atr > 0 else 0.0
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0 else 0.0
        dxs.append(dx)
        if len(dxs) >= 14:
            adx = sum(dxs[-14:]) / 14.0
            out[i + 1] = adx
    return out


def run_count_only_audit(bars: list[H1Bar]) -> dict:
    """Count non-overlapping entry triggers ONLY (ZERO P&L, ZERO returns, ZERO outcomes)."""
    h4 = _resample_h1_to_bucket(bars, 4 * 3600)
    d1 = _resample_h1_to_bucket(bars, 86400)

    d1_epochs = [x[0] for x in d1]
    d1_closes = [x[4] for x in d1]
    d1_adx = _adx14([x[2] for x in d1], [x[3] for x in d1], d1_closes)

    # Map each H4 epoch -> latest strictly COMPLETED D1 index (d1_epoch + 86400 <= h4_epoch)
    h4_d1_idx: list[int | None] = []
    j = -1
    for ep, *_ in h4:
        while j + 1 < len(d1_epochs) and d1_epochs[j + 1] + 86400 <= ep:
            j += 1
        h4_d1_idx.append(j if j >= 0 else None)

    def _bucket_counts(epochs: list[int]) -> dict[str, int]:
        sel = sum(1 for e in epochs if e < SEL_END_EPOCH)
        conf = sum(1 for e in epochs if e >= SEL_END_EPOCH)
        return {"selection_2016_2021": sel, "confirmation_2022_2025": conf, "full_2016_2025": sel + conf}

    counts: dict[str, dict[str, int]] = {}

    # H1: H4 TSMOM / Donchian breakout (L in {20, 40, 60}, K in {20, 40, 60}, non-overlapping cooldown = L//2 H4 bars)
    h4_highs = [x[2] for x in h4]
    h4_lows = [x[3] for x in h4]
    h4_closes = [x[4] for x in h4]
    for vid, L, K in (("H1-V1_L20_K20", 20, 20), ("H1-V2_L40_K40_canonical", 40, 40), ("H1-V3_L60_K60", 60, 60)):
        trig: list[int] = []
        cooldown_until = -1
        for i in range(L, len(h4)):
            if i < cooldown_until:
                continue
            di = h4_d1_idx[i]
            if di is None or di < K:
                continue
            d1_ret = d1_closes[di] - d1_closes[di - K]
            hi_L = max(h4_highs[i - L : i])
            lo_L = min(h4_lows[i - L : i])
            if (h4_closes[i] > hi_L and d1_ret > 0) or (h4_closes[i] < lo_L and d1_ret < 0):
                trig.append(h4[i][0])
                cooldown_until = i + max(6, L // 2)  # Realistic non-overlapping holding spacing
        counts[vid] = _bucket_counts(trig)

    # H2: H1 London/NY Opening-Range Volatility Compression Breakout
    h1_atr20 = _atr14([b.bh for b in bars], [b.bl for b in bars], [b.bc for b in bars])
    by_day: dict[tuple[int, int, int], list[tuple[int, H1Bar]]] = defaultdict(list)
    for idx, b in enumerate(bars):
        by_day[(b.ts.year, b.ts.month, b.ts.day)].append((idx, b))

    for vid, sess_mode, theta in (
        ("H2-V1_london_1.2", "london", 1.2),
        ("H2-V2_ny_1.2", "ny", 1.2),
        ("H2-V3_combined_1.0", "both", 1.0),
    ):
        trig = []
        for day_key in sorted(by_day.keys()):
            day_bars = by_day[day_key]
            windows = []
            if sess_mode in ("london", "both"):
                windows.append((range(1, 7), range(7, 11)))
            if sess_mode in ("ny", "both"):
                windows.append((range(7, 12), range(12, 16)))
            for pre_hrs, trg_hrs in windows:
                pre = [b for _, b in day_bars if b.ts.hour in pre_hrs]
                if len(pre) < 3:
                    continue
                pre_hi = max(b.bh for b in pre)
                pre_lo = min(b.bl for b in pre)
                pre_rng = pre_hi - pre_lo
                fired = False
                for idx, b in day_bars:
                    if b.ts.hour not in trg_hrs or fired:
                        continue
                    atr = h1_atr20[idx]
                    if atr is None or atr <= 0:
                        continue
                    if (pre_rng / atr) <= theta and (b.bc > pre_hi or b.bc < pre_lo):
                        trig.append(b.epoch)
                        fired = True
        counts[vid] = _bucket_counts(trig)

    # H3: H4 Post-Shock Liquidity-Provision Mean Reversion (|close-open| >= z*ATR_H4 & D1 ADX < 22)
    h4_atr14 = _atr14(h4_highs, h4_lows, h4_closes)
    for vid, z in (("H3-V1_z2.0", 2.0), ("H3-V2_z2.5", 2.5)):
        trig = []
        cooldown_until = -1
        for i in range(14, len(h4)):
            if i < cooldown_until:
                continue
            atr = h4_atr14[i]
            di = h4_d1_idx[i]
            if atr is None or atr <= 0 or di is None or d1_adx[di] is None:
                continue
            body = abs(h4[i][4] - h4[i][1])
            if body >= z * atr and d1_adx[di] < 22.0:
                trig.append(h4[i][0])
                cooldown_until = i + 4  # 4 H4-bar time stop
        counts[vid] = _bucket_counts(trig)

    return counts


def analytic_power_comparison(counts: dict[str, dict[str, int]]) -> dict:
    """H3 & H5: Compare Design (a) Time-Split + Holm vs Design (b) Full-Window Fixed-Sequence.

    Target annual edge = +5.0R/year -> mu_trade = 5.0 * years / N.
    Power = Phi(mu_trade * sqrt(N) / sigma_R - z_{1 - alpha}).
    80%-power MDE per trade = (z_{1-alpha} + 0.84162) * sigma_R / sqrt(N).
    80%-power MDE per year  = MDE_trade * (N / years).
    """
    z80 = _norm_ppf(0.80)  # 0.841621

    def _eval(n: int, years: float, alpha_one_sided: float) -> dict:
        if n <= 0:
            return {"n": 0, "power_pct": 0.0, "status": "UNDERPOWERED A PRIORI"}
        z_a = _norm_ppf(1.0 - alpha_one_sided)
        trades_per_yr = n / years
        mu_trade = TARGET_ANNUAL_R / trades_per_yr
        ncp = mu_trade * math.sqrt(n) / SIGMA_R
        power = _norm_cdf(ncp - z_a)
        mde_trade = (z_a + z80) * SIGMA_R / math.sqrt(n)
        mde_annual = mde_trade * trades_per_yr
        # Years needed for 80% power at same trade rate:
        # 5.0 * sqrt(T) / (sigma_R * sqrt(rate)) = z_a + z80 => T = ((z_a + z80) * sigma_R / 5.0)^2 * rate
        yrs_needed = (((z_a + z80) * SIGMA_R / TARGET_ANNUAL_R) ** 2) * trades_per_yr
        return {
            "trades": n,
            "trades_per_year": round(trades_per_yr, 1),
            "target_per_trade_r": round(mu_trade, 4),
            "alpha_one_sided": round(alpha_one_sided, 5),
            "power_for_5R_per_yr_pct": round(100.0 * power, 1),
            "mde80_per_trade_r": round(mde_trade, 4),
            "mde80_per_year_r": round(mde_annual, 2),
            "years_needed_for_80pct_power": round(yrs_needed, 1),
            "gate_status": "POWERED (>=80%)" if power >= 0.80 else "UNDERPOWERED A PRIORI",
        }

    reps = {
        "H1_primary_canonical_V2": counts["H1-V2_L40_K40_canonical"],
        "H1_V1_fast": counts["H1-V1_L20_K20"],
        "H1_V3_slow": counts["H1-V3_L60_K60"],
        "H2_exploratory_V1_london": counts["H2-V1_london_1.2"],
        "H2_exploratory_V2_ny": counts["H2-V2_ny_1.2"],
        "H2_exploratory_V3_both": counts["H2-V3_combined_1.0"],
        "H3_optional_V1_z2.0": counts["H3-V1_z2.0"],
        "H3_optional_V2_z2.5": counts["H3-V2_z2.5"],
    }

    design_a: dict[str, dict] = {}
    design_b: dict[str, dict] = {}
    for name, c in reps.items():
        # Design (a): Confirmation (3.47 yrs) with Holm rank-1 alpha = 0.025 / 3 = 0.00833
        design_a[name] = _eval(c["confirmation_2022_2025"], YEARS_CONF, 0.025 / 3.0)
        # Design (b): Full Training_Extended (9.47 yrs) with fixed-sequence full alpha = 0.025
        design_b[name] = _eval(c["full_2016_2025"], YEARS_FULL, 0.025)

    return {
        "target_annual_edge_r": TARGET_ANNUAL_R,
        "assumed_sigma_r": SIGMA_R,
        "design_a_timesplit_confirmation_holm_alpha_0.00833": design_a,
        "design_b_full_window_fixed_sequence_alpha_0.025": design_b,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    train_bars = load_duka_h1(TRAIN_CSV)
    overlap_bars = load_duka_h1(OVERLAP_CSV)

    data_audit = audit_dukascopy_data(train_bars)
    overlap_audit = audit_overlap_vs_mt5(overlap_bars)
    count_audit = run_count_only_audit(train_bars)
    power_cmp = analytic_power_comparison(count_audit)

    full_report = {
        "stage": "v13_data_and_count_audit_NO_PNL",
        "pnl_or_outcome_analysis_run": False,
        "trials_consumed": 0,
        "validation_or_oos_touched": False,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "data_audit_training_extended": data_audit,
        "overlap_audit_vs_mt5_demo": overlap_audit,
        "count_only_audit": count_audit,
        "power_comparison_h3_h5": power_cmp,
    }
    out_json = OUT_DIR / "v13_audit_report.json"
    out_json.write_text(json.dumps(full_report, indent=2) + "\n", encoding="utf-8")
    h = hashlib.sha256(out_json.read_bytes()).hexdigest()
    (OUT_DIR / "SHA256SUMS.txt").write_text(f"{h}  v13_audit_report.json\n", encoding="utf-8")

    print("=== DATA AUDIT (Training_Extended 2016-01-01 -> 2025-06-20) ===")
    print(f"  Bars: {data_audit['bar_count']} | Schema PASS: {data_audit['schema_pass']} | Point: {data_audit['point_size_asserted']}")
    print(f"  Gaps: {data_audit['gaps']}")
    print(f"  DST rollover last bar UTC hour: {data_audit['dst_rollover_last_bar_hour_utc']}")
    print(f"  Era spreads (pts): {data_audit['era_spread_open_pts']}")
    print("\n=== OVERLAP AUDIT vs MT5 DEMO (2025-06-20 -> 2025-12-31) ===")
    print(f"  Matched H1 bars: {overlap_audit['matched_full_h1_bars']} | Verdict: {overlap_audit['verdict']}")
    print(f"  Close abs diff (pts): {overlap_audit['abs_diff_pts']['close']} | ATR14 ratio: {overlap_audit['atr14_ratio_duka_over_mt5']}")
    print(f"  Duka overlap spread (pts): {overlap_audit['overlap_duka_spread_open_pts']}")
    print("\n=== COUNT-ONLY AUDIT & POWER COMPARISON (+5.0R/yr, sigma_R=1.30) ===")
    for k in power_cmp["design_b_full_window_fixed_sequence_alpha_0.025"]:
        a = power_cmp["design_a_timesplit_confirmation_holm_alpha_0.00833"][k]
        b = power_cmp["design_b_full_window_fixed_sequence_alpha_0.025"][k]
        print(
            f"  {k:26s} | DesignA(Conf 3.5y,a=.0083): N={a['trades']:4d} pwr={a['power_for_5R_per_yr_pct']:5.1f}% MDE={a['mde80_per_year_r']:5.1f}R/y ({a['years_needed_for_80pct_power']:4.1f}y) "
            f"| DesignB(Full 9.5y,a=.025): N={b['trades']:4d} pwr={b['power_for_5R_per_yr_pct']:5.1f}% MDE={b['mde80_per_year_r']:5.1f}R/y ({b['years_needed_for_80pct_power']:4.1f}y)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
