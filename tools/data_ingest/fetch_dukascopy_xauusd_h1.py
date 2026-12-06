"""Isolated Dukascopy XAUUSD H1 Bid+Ask Ingestion Script (H1 / H2).

RESEARCH ONLY: Dukascopy-derived data stays strictly outside git under
C:\\xau-trading-data\\dukascopy_xauusd\\. Downloads ONLY years 2016..2025
(ZERO 2026 data; ZERO Validation 2026-04-01+ or OOS 2026-08-01+ contact).

Outputs:
  1. C:\\xau-trading-data\\dukascopy_xauusd\\xauusd_h1_dukascopy_20160101_20250620_utc.csv
     (Training_Extended: [2016-01-01 00:00 UTC, 2025-06-20 00:00 UTC))
  2. C:\\xau-trading-data\\dukascopy_xauusd\\xauusd_h1_dukascopy_overlap_20250620_20251231_utc.csv
     (Overlap audit ONLY: [2025-06-20 00:00 UTC, 2026-01-01 00:00 UTC))
  3. Metadata sidecar + docs/s2/DATA_MANIFEST.sha256
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import lzma
from pathlib import Path
import ssl
import struct
import sys
import urllib.request

import certifi

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = Path(r"C:\xau-trading-data\dukascopy_xauusd")
RAW_DIR = DATA_ROOT / "raw"
S1_RAW_CSV = Path(r"C:\xau-trading-data\XAUUSD_M5_raw.csv")
MANIFEST_PATH = REPO_ROOT / "docs" / "s2" / "DATA_MANIFEST.sha256"

# Strictly 2016..2025 ONLY — never 2026 (Validation / OOS physically unreachable)
YEARS: tuple[int, ...] = tuple(range(2016, 2026))
TRAIN_START_EPOCH = int(datetime(2016, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
TRAIN_END_EPOCH = int(datetime(2025, 6, 20, 0, 0, tzinfo=timezone.utc).timestamp())
OVERLAP_END_EPOCH = int(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())

POINT_SCALE = Decimal("0.001")  # Dukascopy XAUUSD integer divisor = 1000
MT5_POINT_SIZE = Decimal("0.01")  # Asserted per Amendment A1
TWO_DP = Decimal("0.01")
RECORD_STRUCT = struct.Struct(">IIIIIf")  # 24 bytes: offset_sec, open, close, low, high, volume


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_bi5(year: int, side: str, ssl_ctx: ssl.SSLContext) -> Path:
    url = f"https://datafeed.dukascopy.com/datafeed/XAUUSD/{year}/{side}_candles_hour_1.bi5"
    out_path = RAW_DIR / str(year) / f"{side}_candles_hour_1.bi5"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.is_file() and out_path.stat().st_size > 0:
        return out_path
    req = urllib.request.Request(url, headers={"User-Agent": "xau-research-ingest/1.0"})
    with urllib.request.urlopen(req, context=ssl_ctx, timeout=30) as resp:
        payload = resp.read()
    if len(payload) == 0:
        raise RuntimeError(f"Empty response from {url}")
    out_path.write_bytes(payload)
    return out_path


def decode_bi5_year(path: Path, year: int) -> dict[int, tuple[Decimal, Decimal, Decimal, Decimal, float]]:
    raw = lzma.decompress(path.read_bytes())
    if len(raw) % RECORD_STRUCT.size != 0:
        raise ValueError(f"{path}: decompressed length {len(raw)} not divisible by {RECORD_STRUCT.size}")
    year_start = int(datetime(year, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp())
    bars: dict[int, tuple[Decimal, Decimal, Decimal, Decimal, float]] = {}
    for off, o_i, c_i, l_i, h_i, vol in RECORD_STRUCT.iter_unpack(raw):
        epoch = year_start + off
        o = (Decimal(o_i) * POINT_SCALE).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        h = (Decimal(h_i) * POINT_SCALE).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        l = (Decimal(l_i) * POINT_SCALE).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        c = (Decimal(c_i) * POINT_SCALE).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        # Skip zero-volume synthetic flat weekend filler bars if any
        if o <= Decimal("0") or h <= Decimal("0") or l <= Decimal("0") or c <= Decimal("0"):
            continue
        if not (Decimal("500.00") <= l <= h <= Decimal("6000.00")):
            raise ValueError(f"Out-of-range XAUUSD price at epoch {epoch}: O={o} H={h} L={l} C={c}")
        if l > min(o, c) or h < max(o, c):
            raise ValueError(f"Invalid OHLC envelope at epoch {epoch}: O={o} H={h} L={l} C={c}")
        bars[epoch] = (o, h, l, c, float(vol))
    return bars


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    fields = [
        "timestamp_utc",
        "epoch_sec",
        "bid_open",
        "bid_high",
        "bid_low",
        "bid_close",
        "ask_open",
        "ask_high",
        "ask_low",
        "ask_close",
        "spread_open_pts",
        "spread_close_pts",
        "bid_volume",
        "ask_volume",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    assert MT5_POINT_SIZE == Decimal("0.01"), "XAUUSD point_size must be 0.01"
    ssl_ctx = ssl.create_default_context(cafile=certifi.where())

    raw_files: list[Path] = []
    train_rows: list[dict[str, str]] = []
    overlap_rows: list[dict[str, str]] = []

    for year in YEARS:
        bid_path = download_bi5(year, "BID", ssl_ctx)
        ask_path = download_bi5(year, "ASK", ssl_ctx)
        raw_files.extend([bid_path, ask_path])

        bid_bars = decode_bi5_year(bid_path, year)
        ask_bars = decode_bi5_year(ask_path, year)
        common_epochs = sorted(set(bid_bars.keys()) & set(ask_bars.keys()))

        for ep in common_epochs:
            if ep >= OVERLAP_END_EPOCH:
                continue  # Never include 2026+
            bo, bh, bl, bc, bv = bid_bars[ep]
            ao, ah, al, ac, av = ask_bars[ep]
            # Filter pure zero-volume weekend placeholder bars (vol == 0 on both sides & flat OHLC)
            if bv == 0.0 and av == 0.0 and bo == bh == bl == bc:
                continue
            sp_open = ((ao - bo) / MT5_POINT_SIZE).quantize(Decimal("0.1"))
            sp_close = ((ac - bc) / MT5_POINT_SIZE).quantize(Decimal("0.1"))
            ts = datetime.fromtimestamp(ep, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            row = {
                "timestamp_utc": ts,
                "epoch_sec": str(ep),
                "bid_open": f"{bo:.2f}",
                "bid_high": f"{bh:.2f}",
                "bid_low": f"{bl:.2f}",
                "bid_close": f"{bc:.2f}",
                "ask_open": f"{ao:.2f}",
                "ask_high": f"{ah:.2f}",
                "ask_low": f"{al:.2f}",
                "ask_close": f"{ac:.2f}",
                "spread_open_pts": f"{sp_open:.1f}",
                "spread_close_pts": f"{sp_close:.1f}",
                "bid_volume": f"{bv:.4f}",
                "ask_volume": f"{av:.4f}",
            }
            if TRAIN_START_EPOCH <= ep < TRAIN_END_EPOCH:
                train_rows.append(row)
            elif TRAIN_END_EPOCH <= ep < OVERLAP_END_EPOCH:
                overlap_rows.append(row)

    train_csv = DATA_ROOT / "xauusd_h1_dukascopy_20160101_20250620_utc.csv"
    overlap_csv = DATA_ROOT / "xauusd_h1_dukascopy_overlap_20250620_20251231_utc.csv"
    write_csv(train_csv, train_rows)
    write_csv(overlap_csv, overlap_rows)

    meta = {
        "source_name": "Dukascopy Bank SA Historical Data Feed",
        "symbol": "XAUUSD",
        "timeframe": "H1",
        "point_size": "0.01",
        "digits": 2,
        "contract_size": 100,
        "dukascopy_point_scale": "0.001",
        "license_tier": "RESEARCH_ONLY (personal non-commercial; no redistribution; commercial use requires provider confirmation or licensed feed)",
        "python_version": sys.version,
        "certifi_version": certifi.__version__,
        "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
        "train_extended": {
            "file": str(train_csv),
            "sha256": sha256_file(train_csv),
            "bar_count": len(train_rows),
            "start_utc": train_rows[0]["timestamp_utc"] if train_rows else None,
            "end_utc": train_rows[-1]["timestamp_utc"] if train_rows else None,
        },
        "overlap_audit_only": {
            "file": str(overlap_csv),
            "sha256": sha256_file(overlap_csv),
            "bar_count": len(overlap_rows),
            "start_utc": overlap_rows[0]["timestamp_utc"] if overlap_rows else None,
            "end_utc": overlap_rows[-1]["timestamp_utc"] if overlap_rows else None,
        },
        "validation_or_oos_downloaded": False,
    }
    meta_path = DATA_ROOT / "xauusd_h1_dukascopy_20160101_20250620_utc.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    # Write docs/s2/DATA_MANIFEST.sha256 (committed to git; data stays outside git)
    manifest_lines = [
        f"# DATA_MANIFEST.sha256 — External XAUUSD research datasets (stored outside git under C:\\xau-trading-data\\)",
        f"# Generated UTC: {meta['acquired_at_utc']}",
        f"# License: Dukascopy data is RESEARCH ONLY (no redistribution, no client/commercial use).",
        f"{sha256_file(S1_RAW_CSV)}  {S1_RAW_CSV}",
        f"{meta['train_extended']['sha256']}  {train_csv}",
        f"{meta['overlap_audit_only']['sha256']}  {overlap_csv}",
        f"{sha256_file(meta_path)}  {meta_path}",
    ]
    for rf in sorted(raw_files):
        manifest_lines.append(f"{sha256_file(rf)}  {rf}")
    MANIFEST_PATH.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

    print(
        f"Dukascopy H1 ingestion complete (ZERO Validation/OOS data):\n"
        f"  Training_Extended : {len(train_rows)} H1 bars ({meta['train_extended']['start_utc']} -> {meta['train_extended']['end_utc']})\n"
        f"  Overlap Audit Only: {len(overlap_rows)} H1 bars ({meta['overlap_audit_only']['start_utc']} -> {meta['overlap_audit_only']['end_utc']})\n"
        f"  Manifest written  : {MANIFEST_PATH}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
