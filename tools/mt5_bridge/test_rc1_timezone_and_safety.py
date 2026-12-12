"""RC1 verification tests for MT5 timezone conversions, DST transitions, and bridge safety."""

from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

BRIDGE_DIR = Path(__file__).resolve().parent
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

from mt5_time import (
    DEFAULT_MT5_SERVER_TZ,
    resolve_live_tick_utc,
    server_epoch_ms_to_utc,
    server_epoch_to_utc,
)


class RC1MT5TimezoneTests(unittest.TestCase):
    def test_winter_timestamps_eu_us_and_utc(self) -> None:
        # 2026-01-15 12:00:00 server time -> UTC+2 for EET (EU & US), UTC+0 for UTC
        srv = int(datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(
            server_epoch_to_utc(srv, "Europe/Nicosia"),
            datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            server_epoch_to_utc(srv, "EET_US_DST"),
            datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            server_epoch_to_utc(srv, "UTC"),
            datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc),
        )

    def test_summer_timestamps_eu_us_and_utc(self) -> None:
        # 2026-07-15 15:00:00 server time -> UTC+3 for EEST (EU & US), UTC+0 for UTC
        srv = int(datetime(2026, 7, 15, 15, 0, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(
            server_epoch_to_utc(srv, "Europe/Nicosia"),
            datetime(2026, 7, 15, 12, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            server_epoch_to_utc(srv, "EET_US_DST"),
            datetime(2026, 7, 15, 12, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            server_epoch_to_utc(srv, "UTC"),
            datetime(2026, 7, 15, 15, 0, 0, tzinfo=timezone.utc),
        )

    def test_dst_divergence_between_eu_and_us_brokers(self) -> None:
        # 2026-03-18: US DST started (2nd Sun Mar = Mar 8), EU DST not yet started (last Sun Mar = Mar 29)
        srv = int(datetime(2026, 3, 18, 12, 0, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(
            server_epoch_to_utc(srv, "Europe/Nicosia"),
            datetime(2026, 3, 18, 10, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            server_epoch_to_utc(srv, "EET_US_DST"),
            datetime(2026, 3, 18, 9, 0, 0, tzinfo=timezone.utc),
        )

    def test_dst_spring_forward_boundary_eu(self) -> None:
        # EU DST 2026 starts 2026-03-29 01:00 UTC (03:00 EET -> 04:00 EEST)
        before_srv = int(datetime(2026, 3, 29, 2, 55, 0, tzinfo=timezone.utc).timestamp())
        after_srv = int(datetime(2026, 3, 29, 4, 5, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(
            server_epoch_to_utc(before_srv, "Europe/Nicosia"),
            datetime(2026, 3, 29, 0, 55, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            server_epoch_to_utc(after_srv, "Europe/Nicosia"),
            datetime(2026, 3, 29, 1, 5, 0, tzinfo=timezone.utc),
        )

    def test_auto_mode_stale_weekend_tick_falls_back_safely_without_crash(self) -> None:
        # Friday close tick at 2026-01-16 23:59:00 server (21:59 UTC), evaluated on Sunday 2026-01-18 12:00 UTC
        fri_srv_ms = int(datetime(2026, 1, 16, 23, 59, 0, tzinfo=timezone.utc).timestamp()) * 1000
        sun_now = datetime(2026, 1, 18, 12, 0, 0, tzinfo=timezone.utc).timestamp()
        utc_dt, offset_sec, mode = resolve_live_tick_utc(
            fri_srv_ms,
            now_utc_epoch=sun_now,
            configured_tz="AUTO",
            fallback_tz=DEFAULT_MT5_SERVER_TZ,
        )
        self.assertEqual(utc_dt, datetime(2026, 1, 16, 21, 59, 0, tzinfo=timezone.utc))
        self.assertEqual(offset_sec, 7200)
        self.assertTrue(mode.startswith("FALLBACK_STALE_TICK:"))

    def test_auto_mode_live_tick_detects_non_nicosia_broker_offset(self) -> None:
        # Broker on UTC+0 (e.g., UK/UTC server), live tick 5s ago
        now_utc = datetime(2026, 7, 15, 12, 0, 10, tzinfo=timezone.utc).timestamp()
        tick_ms = int((now_utc - 5) * 1000)
        utc_dt, offset_sec, mode = resolve_live_tick_utc(
            tick_ms,
            now_utc_epoch=now_utc,
            configured_tz="AUTO",
            fallback_tz="UTC",
        )
        self.assertEqual(offset_sec, 0)
        self.assertEqual(mode, "AUTO_LIVE")
        self.assertEqual(utc_dt, datetime(2026, 7, 15, 12, 0, 5, tzinfo=timezone.utc))

    def test_candle_ordering_and_millisecond_preservation(self) -> None:
        srv_ms = int(datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc).timestamp()) * 1000 + 456
        dt = server_epoch_ms_to_utc(srv_ms, "Europe/Nicosia")
        self.assertEqual(dt.microsecond, 456000)
        self.assertEqual(dt.tzinfo, timezone.utc)


if __name__ == "__main__":
    unittest.main()
