"""J1 / J2 / J3 / J5: Export MetaQuotes-Demo XAUUSD H1 & native H4 (2004-06-11 -> 2025-06-19),
convert to verified UTC (Europe/Nicosia EU DST: UTC+2 winter / UTC+3 summer), write
DATA_MANIFEST.sha256, run J3 per-year data-quality gates, and run J5 count-only audit + power.

STRICT RULES:
  - Exports strictly 2004-06-11 -> 2025-06-19 ONLY (nothing after 2025-06-19; ZERO Validation/OOS).
  - Data stays strictly outside git under C:\\xau-trading-data\\mt5_xauusd\\.
  - ZERO P&L, ZERO fills, ZERO price-outcome analysis, ZERO trials consumed.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import sys

import MetaTrader5 as mt5

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = Path(r"C:\xau-trading-data\mt5_xauusd")
S1_RAW_CSV = Path(r"C:\xau-trading-data\XAUUSD_M5_raw.csv")
MANIFEST_PATH = REPO_ROOT / "docs" / "s2" / "DATA_MANIFEST.sha256"
PEEKING_LOG = REPO_ROOT / "results" / "s2" / "peeking_log.jsonl"
AUDIT_OUT_DIR = REPO_ROOT / "results" / "s2" / "j3_j5_mt5_audit"
TERM_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"

CUTOFF_UTC_EPOCH = int(datetime(2025, 6, 20, 0, 0, tzinfo=timezone.utc).timestamp())
MAX_MISSING_PCT_GATE = 8.0
SIGMA_R = 1.30
TARGET_ANNUAL_R = 5.0
ALPHA_DESIGN_B = 0.025


def _eu_dst_bounds_utc(year: int) -> tuple[int, int]:
    """EU DST (Europe/Nicosia): last Sunday of March 01:00 UTC -> last Sunday of October 01:00 UTC."""
    mar31 = datetime(year, 3, 31, tzinfo=timezone.utc)
    last_sun_mar = 31 - (mar31.weekday() + 1) % 7
    dst_start = int(datetime(year, 3, last_sun_mar, 1, 0, tzinfo=timezone.utc).timestamp())
    oct31 = datetime(year, 10, 31, tzinfo=timezone.utc)
    last_sun_oct = 31 - (oct31.weekday() + 1) % 7
    dst_end = int(datetime(year, 10, last_sun_oct, 1, 0, tzinfo=timezone.utc).timestamp())
    return dst_start, dst_end


def server_epoch_to_utc_epoch(srv_epoch: int) -> int:
    """Convert MetaQuotes-Demo pseudo-Unix server epoch (EET/EEST, EU DST) to true UTC epoch."""
    # Approximate year from srv_epoch
    yr = datetime.fromtimestamp(srv_epoch, tz=timezone.utc).year
    dst_start, dst_end = _eu_dst_bounds_utc(yr)
    # In EEST (+3h), srv_epoch = utc_epoch + 10800 -> transition at srv_epoch = dst_start + 7200..10800
    # Try UTC+3 first:
    cand_utc3 = srv_epoch - 3 * 3600
    if dst_start <= cand_utc3 < dst_end:
        return cand_utc3
    return srv_epoch - 2 * 3600


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _expected_trading_h1_bars(year: int, start_date: date, end_date_excl: date) -> int:
    """Expected H1 trading bars = 23 hours per Mon-Fri weekday inside [start_date, end_date_excl)."""
    d = max(start_date, date(year, 1, 1))
    end = min(end_date_excl, date(year + 1, 1, 1))
    weekdays = 0
    while d < end:
        if d.weekday() < 5:
            weekdays += 1
        d += timedelta(days=1)
    return weekdays * 23


def _export_tf(symbol: str, tf_const: int) -> list[dict]:
    rows_by_utc: dict[int, dict] = {}
    for yr in range(2004, 2026):
        y_start = datetime(yr, 1, 1, 0, 0, tzinfo=timezone.utc)
        # Pad +6h on upper query bound so server-time UTC+3 bars just before 2025-06-20 00:00 UTC are included,
        # then filter strictly on converted true UTC epoch < CUTOFF_UTC_EPOCH
        y_end = min(
            datetime(2025, 6, 20, 6, 0, tzinfo=timezone.utc),
            datetime(yr + 1, 1, 2, 0, 0, tzinfo=timezone.utc),
        )
        if y_start >= y_end:
            break
        rates = mt5.copy_rates_range(symbol, tf_const, y_start, y_end)
        if rates is None or len(rates) == 0:
            continue
        for r in rates:
            srv_ep = int(r["time"])
            utc_ep = server_epoch_to_utc_epoch(srv_ep)
            if utc_ep >= CUTOFF_UTC_EPOCH:
                continue  # Strictly nothing after 2025-06-19 23:59:59 UTC
            o = Decimal(f"{float(r['open']):.2f}")
            h = Decimal(f"{float(r['high']):.2f}")
            l = Decimal(f"{float(r['low']):.2f}")
            c = Decimal(f"{float(r['close']):.2f}")
            rows_by_utc[utc_ep] = {
                "timestamp_utc": datetime.fromtimestamp(utc_ep, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_utc": utc_ep,
                "server_time_raw": datetime.fromtimestamp(srv_ep, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                "bid_open": f"{o:.2f}",
                "bid_high": f"{h:.2f}",
                "bid_low": f"{l:.2f}",
                "bid_close": f"{c:.2f}",
                "tick_volume": int(r["tick_volume"]),
                "bar_spread_raw_not_cost": int(r["spread"]),
            }
    return [rows_by_utc[k] for k in sorted(rows_by_utc.keys())]


def _write_csv(path: Path, rows: list[dict]) -> None:
    fields = [
        "timestamp_utc",
        "epoch_utc",
        "server_time_raw",
        "bid_open",
        "bid_high",
        "bid_low",
        "bid_close",
        "tick_volume",
        "bar_spread_raw_not_cost",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def run_j3_quality_gates(h1_rows: list[dict]) -> dict:
    by_year: dict[int, list[dict]] = defaultdict(list)
    for r in h1_rows:
        yr = datetime.fromtimestamp(r["epoch_utc"], tz=timezone.utc).year
        by_year[yr].append(r)

    first_date = datetime.fromtimestamp(h1_rows[0]["epoch_utc"], tz=timezone.utc).date()
    end_excl = date(2025, 6, 20)

    per_year: dict[int, dict] = {}
    prev_close: float | None = None
    prev_ep: int | None = None

    for yr in sorted(by_year.keys()):
        yr_rows = by_year[yr]
        exp_bars = _expected_trading_h1_bars(yr, first_date, end_excl)
        actual = len(yr_rows)
        missing_pct = round(max(0.0, 100.0 * (exp_bars - actual) / exp_bars), 2) if exp_bars > 0 else 0.0

        invalid_ohlc = 0
        non_pos = 0
        non_mono = 0
        outlier_jumps = 0
        for r in yr_rows:
            o = float(r["bid_open"]); h = float(r["bid_high"]); l = float(r["bid_low"]); c = float(r["bid_close"])
            if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                non_pos += 1
            if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9:
                invalid_ohlc += 1
            if prev_ep is not None and r["epoch_utc"] <= prev_ep:
                non_mono += 1
            if prev_close is not None and abs(c / prev_close - 1.0) > 0.05:
                outlier_jumps += 1
            prev_close = c
            prev_ep = r["epoch_utc"]

        # Note: 2004 is a partial first year starting Jun 11; evaluate missing% against Jun 11..Dec 31 AND also flag partial-year density
        passes = (missing_pct <= MAX_MISSING_PCT_GATE) and (invalid_ohlc == 0) and (non_pos == 0) and (non_mono == 0)
        per_year[yr] = {
            "actual_h1_bars": actual,
            "expected_h1_bars": exp_bars,
            "missing_pct": missing_pct,
            "invalid_ohlc": invalid_ohlc,
            "non_positive": non_pos,
            "non_monotonic": non_mono,
            "outlier_jumps_gt_5pct": outlier_jumps,
            "pass_gate": passes,
        }

    # Contiguous passing years ending at 2025
    years_desc = sorted(per_year.keys(), reverse=True)
    primary_years: list[int] = []
    for yr in years_desc:
        if per_year[yr]["pass_gate"]:
            primary_years.append(yr)
        else:
            break
    primary_years.sort()
    sensitivity_years = [yr for yr in sorted(per_year.keys()) if yr not in primary_years]

    return {
        "gate_thresholds": {
            "max_missing_h1_pct_per_year": MAX_MISSING_PCT_GATE,
            "ohlc_sanity_required": True,
            "zero_duplicates_monotonic_required": True,
            "outlier_jump_flag_pct": 5.0,
        },
        "per_year": per_year,
        "primary_window_years": primary_years,
        "primary_start_year": primary_years[0] if primary_years else None,
        "primary_end_utc": "2025-06-19T23:59:59Z",
        "sensitivity_only_failing_years": sensitivity_years,
    }


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    lo, hi = -8.0, 8.0
    for _ in range(80):
        m = 0.5 * (lo + hi)
        if _norm_cdf(m) < p:
            lo = m
        else:
            hi = m
    return 0.5 * (lo + hi)


def _atr14(highs: list[float], lows: list[float], closes: list[float]) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    trs: list[float] = []
    for i in range(len(closes)):
        tr = (highs[i] - lows[i]) if i == 0 else max(
            highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])
        )
        trs.append(tr)
        if i >= 13:
            out[i] = sum(trs[i - 13 : i + 1]) / 14.0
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
        tr_l.append(tr)
        pdm_l.append(up if (up > dn and up > 0) else 0.0)
        mdm_l.append(dn if (dn > up and dn > 0) else 0.0)
    atr = sum(tr_l[:14]); pdm_s = sum(pdm_l[:14]); mdm_s = sum(mdm_l[:14])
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
            out[i + 1] = sum(dxs[-14:]) / 14.0
    return out


def _resample_utc(h1_rows: list[dict], bucket_sec: int) -> list[tuple[int, float, float, float, float]]:
    buckets: dict[int, list[dict]] = defaultdict(list)
    for r in h1_rows:
        k = (r["epoch_utc"] // bucket_sec) * bucket_sec
        buckets[k].append(r)
    out = []
    for k in sorted(buckets.keys()):
        g = buckets[k]
        out.append((
            k,
            float(g[0]["bid_open"]),
            max(float(x["bid_high"]) for x in g),
            min(float(x["bid_low"]) for x in g),
            float(g[-1]["bid_close"]),
        ))
    return out


def run_j5_count_audit_and_power(h1_rows: list[dict], primary_start_year: int) -> dict:
    """Count-only signal audit (ZERO fills, ZERO P&L) on Primary Window + analytic power at alpha=0.025."""
    start_ep = int(datetime(primary_start_year, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
    prim_h1 = [r for r in h1_rows if r["epoch_utc"] >= start_ep]
    years = (CUTOFF_UTC_EPOCH - start_ep) / (365.25 * 86400)

    # Rebuild H4 and D1 causally in true UTC from H1
    h4 = _resample_utc(prim_h1, 4 * 3600)
    d1 = _resample_utc(prim_h1, 86400)
    d1_epochs = [x[0] for x in d1]
    d1_closes = [x[4] for x in d1]
    d1_adx = _adx14([x[2] for x in d1], [x[3] for x in d1], d1_closes)

    h4_d1_idx: list[int | None] = []
    j = -1
    for ep, *_ in h4:
        while j + 1 < len(d1_epochs) and d1_epochs[j + 1] + 86400 <= ep:
            j += 1
        h4_d1_idx.append(j if j >= 0 else None)

    h4_h = [x[2] for x in h4]; h4_l = [x[3] for x in h4]; h4_c = [x[4] for x in h4]
    h4_atr14 = _atr14(h4_h, h4_l, h4_c)

    counts: dict[str, int] = {}

    # H1 TSMOM variants (non-overlapping realistic spacing L//2)
    for vid, L, K in (("H1_V2_canonical_L40_K40", 40, 40), ("H1_V1_fast_L20_K20", 20, 20), ("H1_V3_slow_L60_K60", 60, 60)):
        c_n = 0
        cd = -1
        for i in range(L, len(h4)):
            if i < cd:
                continue
            di = h4_d1_idx[i]
            if di is None or di < K:
                continue
            d1_ret = d1_closes[di] - d1_closes[di - K]
            if (h4_c[i] > max(h4_h[i - L : i]) and d1_ret > 0) or (h4_c[i] < min(h4_l[i - L : i]) and d1_ret < 0):
                c_n += 1
                cd = i + max(6, L // 2)
        counts[vid] = c_n

    # H2 H1 Session Volatility-Compression Breakout (true UTC hours!)
    h1_atr20 = _atr14([float(r["bid_high"]) for r in prim_h1], [float(r["bid_low"]) for r in prim_h1], [float(r["bid_close"]) for r in prim_h1])
    by_day: dict[tuple[int, int, int], list[tuple[int, dict, int]]] = defaultdict(list)
    for idx, r in enumerate(prim_h1):
        dt = datetime.fromtimestamp(r["epoch_utc"], tz=timezone.utc)
        by_day[(dt.year, dt.month, dt.day)].append((idx, r, dt.hour))

    for vid, mode, theta in (("H2_V1_london_1.2", "london", 1.2), ("H2_V2_ny_1.2", "ny", 1.2), ("H2_V3_combined_1.0", "both", 1.0)):
        c_n = 0
        for dk in sorted(by_day.keys()):
            dbars = by_day[dk]
            wins = []
            if mode in ("london", "both"):
                wins.append((range(1, 7), range(7, 11)))
            if mode in ("ny", "both"):
                wins.append((range(7, 12), range(12, 16)))
            for pre_h, trg_h in wins:
                pre = [r for _, r, hr in dbars if hr in pre_h]
                if len(pre) < 3:
                    continue
                phi = max(float(x["bid_high"]) for x in pre)
                plo = min(float(x["bid_low"]) for x in pre)
                prng = phi - plo
                fired = False
                for idx, r, hr in dbars:
                    if hr not in trg_h or fired:
                        continue
                    atr = h1_atr20[idx]
                    if atr is None or atr <= 0:
                        continue
                    bc = float(r["bid_close"])
                    if (prng / atr) <= theta and (bc > phi or bc < plo):
                        c_n += 1
                        fired = True
        counts[vid] = c_n

    # H3 H4 Post-Shock Mean Reversion (|close-open| >= z*ATR_H4 & D1 ADX < 22)
    for vid, z in (("H3_V1_z2.0", 2.0), ("H3_V2_z2.5", 2.5)):
        c_n = 0
        cd = -1
        for i in range(14, len(h4)):
            if i < cd:
                continue
            atr = h4_atr14[i]
            di = h4_d1_idx[i]
            if atr is None or atr <= 0 or di is None or d1_adx[di] is None:
                continue
            if abs(h4[i][4] - h4[i][1]) >= z * atr and d1_adx[di] < 22.0:
                c_n += 1
                cd = i + 4
        counts[vid] = c_n

    # Compute exact power for +5.0R/yr at alpha = 0.025 (Design b, full Primary Window)
    za = _norm_ppf(1.0 - ALPHA_DESIGN_B)
    z80 = _norm_ppf(0.80)
    results: dict[str, dict] = {}
    for vid, n in counts.items():
        rate = n / years
        mu_trade = TARGET_ANNUAL_R / rate if rate > 0 else float("inf")
        pwr = 100.0 * _norm_cdf(mu_trade * math.sqrt(n) / SIGMA_R - za) if n > 0 else 0.0
        mde_tr = (za + z80) * SIGMA_R / math.sqrt(n) if n > 0 else float("inf")
        mde_yr = mde_tr * rate if n > 0 else float("inf")
        yrs_80 = (((za + z80) * SIGMA_R / TARGET_ANNUAL_R) ** 2) * rate
        decision = (
            "RUN (>=80%)" if pwr >= 80.0 else
            "MARGINAL (70-80%, ASK USER)" if pwr >= 70.0 else
            "UNDERPOWERED A PRIORI (<70%, 0 TRIALS)"
        )
        results[vid] = {
            "total_signals": n,
            "trades_per_year": round(rate, 1),
            "target_per_trade_r_for_5R_yr": round(mu_trade, 4),
            "power_at_alpha_0.025_pct": round(pwr, 1),
            "mde80_per_trade_r": round(mde_tr, 4),
            "mde80_per_year_r": round(mde_yr, 2),
            "years_needed_for_80pct": round(yrs_80, 1),
            "j5_decision": decision,
        }

    return {
        "primary_window": f"{primary_start_year}-01-01 -> 2025-06-19 ({years:.2f} years)",
        "h4_source": "UTC-rebuilt causally from UTC-converted H1 bars (avoids server-clock DST shifts)",
        "target_annual_edge_r": TARGET_ANNUAL_R,
        "assumed_sigma_r": SIGMA_R,
        "alpha_one_sided": ALPHA_DESIGN_B,
        "pnl_or_fills_computed": False,
        "trials_consumed": 0,
        "variants": results,
    }


def main() -> int:
    if not mt5.initialize(path=TERM_PATH, timeout=30000):
        print(f"MT5 initialize failed: {mt5.last_error()}", file=sys.stderr)
        return 1

    try:
        acct = mt5.account_info()
        sinfo = mt5.symbol_info("XAUUSD")
        assert sinfo is not None, "XAUUSD symbol not found"
        assert Decimal(str(sinfo.point)) == Decimal("0.01"), f"Expected point 0.01, got {sinfo.point}"
        assert sinfo.digits == 2, f"Expected digits 2, got {sinfo.digits}"
        assert Decimal(str(sinfo.trade_contract_size)) == Decimal("100.0"), f"Expected contract 100, got {sinfo.trade_contract_size}"

        h1_rows = _export_tf("XAUUSD", mt5.TIMEFRAME_H1)
        h4_rows = _export_tf("XAUUSD", mt5.TIMEFRAME_H4)
    finally:
        mt5.shutdown()

    h1_csv = DATA_ROOT / "xauusd_h1_mt5_20040611_20250619_utc.csv"
    h4_csv = DATA_ROOT / "xauusd_h4_native_mt5_20040611_20250619_utc.csv"
    _write_csv(h1_csv, h1_rows)
    _write_csv(h4_csv, h4_rows)

    meta = {
        "source_name": f"Own MT5 Demo Export ({acct.server if acct else 'MetaQuotes-Demo'})",
        "symbol": "XAUUSD",
        "point_size": "0.01",
        "digits": 2,
        "contract_size": "100",
        "timezone_conversion": "MetaQuotes-Demo EET/EEST (Europe/Nicosia, EU DST: UTC+2 winter / UTC+3 summer) -> true UTC",
        "h1_file": str(h1_csv),
        "h1_sha256": sha256_file(h1_csv),
        "h1_bar_count": len(h1_rows),
        "h1_start_utc": h1_rows[0]["timestamp_utc"],
        "h1_end_utc": h1_rows[-1]["timestamp_utc"],
        "h4_native_file": str(h4_csv),
        "h4_native_sha256": sha256_file(h4_csv),
        "h4_native_bar_count": len(h4_rows),
        "h4_native_start_utc": h4_rows[0]["timestamp_utc"],
        "h4_native_end_utc": h4_rows[-1]["timestamp_utc"],
        "validation_or_oos_included": False,
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    meta_path = DATA_ROOT / "xauusd_mt5_20040611_20250619.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    # Write docs/s2/DATA_MANIFEST.sha256 (committed; raw data stays outside git)
    manifest_lines = [
        "# DATA_MANIFEST.sha256 — External XAUUSD datasets (stored outside git under C:\\xau-trading-data\\)",
        f"# Exported UTC: {meta['exported_at_utc']}",
        f"# Source: {meta['source_name']} (Option B; ZERO AWS; ZERO Validation/OOS)",
        f"{sha256_file(S1_RAW_CSV)}  {S1_RAW_CSV}",
        f"{meta['h1_sha256']}  {h1_csv}",
        f"{meta['h4_native_sha256']}  {h4_csv}",
        f"{sha256_file(meta_path)}  {meta_path}",
    ]
    MANIFEST_PATH.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

    j3 = run_j3_quality_gates(h1_rows)
    j5 = run_j5_count_audit_and_power(h1_rows, j3["primary_start_year"])

    AUDIT_OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "meta": meta,
        "j3_quality_gates": j3,
        "j5_count_only_audit_and_power": j5,
    }
    rep_path = AUDIT_OUT_DIR / "j3_j5_audit_report.json"
    rep_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (AUDIT_OUT_DIR / "SHA256SUMS.txt").write_text(
        f"{sha256_file(rep_path)}  j3_j5_audit_report.json\n", encoding="utf-8"
    )

    # Append J1/J2/J3/J5 audit entry to peeking_log.jsonl
    with PEEKING_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "event": "j1_j2_j3_j5_mt5_export_and_count_audit",
            "source": meta["source_name"],
            "cutoff_utc": "2025-06-19T23:59:59Z",
            "j2_timezone_rule": "Europe/Nicosia (UTC+2 winter / UTC+3 summer, EU DST) -> UTC",
            "j2_s1_finding": "S1 XAUUSD_M5_raw.csv time_epoch is raw MetaQuotes-Demo server time labeled +00:00 (3030/3030 exact OHLC match when both converted)",
            "j3_primary_start_year": j3["primary_start_year"],
            "j3_sensitivity_years": j3["sensitivity_only_failing_years"],
            "pnl_or_fills_computed": False,
            "trials_consumed": 0,
            "validation_or_oos_touched": False,
        }) + "\n")

    print(f"J1 Export Complete: H1={len(h1_rows)} ({meta['h1_start_utc']}..{meta['h1_end_utc']}), H4_native={len(h4_rows)}")
    print(f"J3 Primary Window: {j3['primary_start_year']}-01-01 -> 2025-06-19 | Failing/Sensitivity Years: {j3['sensitivity_only_failing_years']}")
    print("J5 Count-Only Audit & Power (+5.0R/yr, alpha=0.025, sigma_R=1.30):")
    for vid, v in j5["variants"].items():
        print(
            f"  {vid:25s} | N={v['total_signals']:4d} ({v['trades_per_year']:5.1f}/yr) | mu={v['target_per_trade_r_for_5R_yr']:.4f}R "
            f"| pwr={v['power_at_alpha_0.025_pct']:5.1f}% | MDE80={v['mde80_per_year_r']:5.2f}R/yr ({v['years_needed_for_80pct']:4.1f}y) | {v['j5_decision']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
