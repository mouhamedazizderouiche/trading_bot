"""Condition D3 & D5 tests: HTF rollover persistence, weekend/unplanned reset, bit-for-bit S2-B/C/D identity."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from research.strategy_s2.advisor.rule_selector import select_strategy_rule_based
from research.strategy_s2.data_loader import load_partition_candles, sha256_file
from research.strategy_s2.engine import evaluate_strategy_signals
from research.strategy_s2.indicators import causal_htf_ema_bias
from research.strategy_s2.library import ACTIVE_LIBRARY_IDS, RESEARCH_ONLY_IDS, load_library_strategy
from research.strategy_s2.types import Candle, RegimeSnapshot

REPO_ROOT = Path(__file__).resolve().parents[3]
MANIFEST_V1_2 = REPO_ROOT / "docs" / "s2" / "MANIFEST_v1.2.sha256"

# Pre-change SHA-256 hashes captured in D1 BEFORE any D2 code edits
EXPECTED_PRE_D2_SIGNAL_HASHES = {
    "s2_b_pullback_window": "b1e39041422a89e2010ad76bb7ef093a7e51a4404e0f131eb0ad6813316515a4",
    "s2_c_session_breakout": "2fd3a7d965f88ac1d58ea3c2cab822ab3fd35347e6384579a5f0740a3d927348",
    "s2_d_range_reversion": "c983732249a700ac813f71854ae488905638492feebfaec011fd4064cd364de1",
}


def _make_bar(epoch: int, close: Decimal, seg: int = 0) -> Candle:
    return Candle(
        epoch_sec=epoch,
        timestamp_utc=datetime.fromtimestamp(epoch, tz=timezone.utc),
        open=close,
        high=close + Decimal("0.50"),
        low=close - Decimal("0.50"),
        close=close,
        tick_volume=100,
        segment_id=seg,
    )


def test_htf_persists_across_scheduled_rollover_and_resets_on_unplanned_and_weekend():
    """D3: HTF EMA persists across scheduled 22:00-23:05 UTC rollover, resets on unplanned gap & weekend."""
    # Day 1: 2025-07-01 20:00..21:55 UTC (24 M5 bars = 2 H1 buckets: 20:00 and 21:00)
    t_start = int(datetime(2025, 7, 1, 20, 0, tzinfo=timezone.utc).timestamp())
    bars: list[Candle] = [_make_bar(t_start + i * 300, Decimal("2600.00") + Decimal(i), 0) for i in range(24)]

    # Scheduled daily rollover gap: 21:55 -> 23:00 UTC (delta = 3900s, B2 window)
    t_post_roll = int(datetime(2025, 7, 1, 23, 0, tzinfo=timezone.utc).timestamp())
    bars.extend(_make_bar(t_post_roll + i * 300, Decimal("2630.00") + Decimal(i), 1) for i in range(12))

    he, _ = causal_htf_ema_bias(bars, htf_seconds=3600, period=2, persist_across_rollover=True)
    # After 2 closed H1 buckets (20:00 and 21:00) + rollover into 23:00, HTF EMA MUST be warmed up (not None)
    assert he[24] is not None, "HTF EMA failed to persist across scheduled daily rollover"

    # Now add an UNPLANNED 90-minute gap mid-day (00:00 -> 01:30 UTC, outside 22:00-01:00 window)
    t_unplanned = int(datetime(2025, 7, 2, 1, 30, tzinfo=timezone.utc).timestamp())
    bars.append(_make_bar(t_unplanned, Decimal("2650.00"), 2))
    he2, _ = causal_htf_ema_bias(bars, htf_seconds=3600, period=2, persist_across_rollover=True)
    assert he2[-1] is None, "HTF EMA MUST reset across an unplanned daytime data gap"

    # Weekend reset: Friday 20:00..21:55 UTC -> Sunday 23:00 UTC (> 40h)
    fri_start = int(datetime(2025, 7, 4, 20, 0, tzinfo=timezone.utc).timestamp())
    wk_bars = [_make_bar(fri_start + i * 300, Decimal("2600.00"), 0) for i in range(24)]
    sun_open = int(datetime(2025, 7, 6, 23, 0, tzinfo=timezone.utc).timestamp())
    wk_bars.append(_make_bar(sun_open, Decimal("2610.00"), 1))
    he_wk, _ = causal_htf_ema_bias(wk_bars, htf_seconds=3600, period=2, persist_across_rollover=True)
    assert he_wk[-1] is None, "HTF EMA MUST reset across weekend boundary"


def test_s2b_s2c_s2d_signals_bit_for_bit_identical_after_d2():
    """D3: Verify S2-B, S2-C, S2-D signal streams on Training+Validation are bit-for-bit unchanged."""
    train = load_partition_candles("training")
    val = load_partition_candles("validation")
    for sid, expected_hash in EXPECTED_PRE_D2_SIGNAL_HASHES.items():
        defn = load_library_strategy(sid)
        sigs = evaluate_strategy_signals(defn, train) + evaluate_strategy_signals(defn, val)
        h = hashlib.sha256()
        for s in sigs:
            h.update(f"{s.candle_epoch_sec}|{s.side}|{s.proposed_stop_loss}|{s.rationale}\n".encode())
        assert h.hexdigest() == expected_hash, f"{sid} signals changed after D2!"


def test_s2d_excluded_from_active_library_and_selector():
    """D5: S2-D is research-only (NOT TESTABLE) and never recommended by rule_selector."""
    assert "s2_d_range_reversion" not in ACTIVE_LIBRARY_IDS
    assert "s2_d_range_reversion" in RESEARCH_ONLY_IDS
    snap = RegimeSnapshot(
        epoch_sec=1751353200,
        timestamp_utc=datetime(2025, 7, 1, 3, 0, tzinfo=timezone.utc),
        atr_points=Decimal("60"),
        atr_percentile_100=Decimal("40"),
        adx_14=Decimal("15"),
        trend_efficiency_20=Decimal("0.15"),
        ema_slope_points=Decimal("2"),
        regime_state="RANGE",
        session_utc="ASIA",
        spread_state="NORMAL",
        scheduled_news_window=False,
    )
    rec = select_strategy_rule_based(snap)
    assert rec.strategy_id == "NO_RECOMMENDATION"
    assert "NOT_TESTABLE" in " ".join(rec.evidence_refs)


def test_manifest_v1_2_all_hashes_match():
    assert MANIFEST_V1_2.is_file()
    lines = [l.strip() for l in MANIFEST_V1_2.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) >= 12
    for line in lines:
        expected, rel_path = line.split("  ", 1)
        assert sha256_file(REPO_ROOT / rel_path) == expected, f"v1.2 manifest mismatch: {rel_path}"
