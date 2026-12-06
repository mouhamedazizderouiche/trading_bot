from datetime import datetime, timezone
import unittest

from mt5_time import (
    detect_live_server_offset_sec,
    mt5_epoch_ms_to_utc,
    resolve_server_tz,
    server_epoch_ms_to_utc,
    server_epoch_to_utc,
)


def _srv_epoch(y: int, m: int, d: int, h: int, mi: int = 0) -> int:
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp())


class MT5TimeTests(unittest.TestCase):

    def test_epoch_milliseconds_convert_directly_to_utc(self):
        result = mt5_epoch_ms_to_utc(1795815899484)

        self.assertEqual(
            result,
            datetime(2026, 11, 27, 21, 44, 59, 484000, tzinfo=timezone.utc),
        )

    def test_conversion_preserves_millisecond_precision(self):
        result = mt5_epoch_ms_to_utc(1794572929902)

        self.assertEqual(result.microsecond, 902000)
        self.assertEqual(result.utcoffset().total_seconds(), 0)

    def test_invalid_timestamp_is_rejected(self):
        for value in (0, -1, True, False, 1.5, "1795815899484", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    mt5_epoch_ms_to_utc(value)

    def test_seven_verified_nfp_cpi_anchor_dates_europe_nicosia(self):
        """All 7 verified MetaQuotes-Demo macro anchors (Europe/Nicosia EU DST)."""
        anchors = [
            # US-vs-EU DST gap weeks (US on EDT 12:30 UTC, EU still winter -> UTC+2 => 14:30 server)
            ((2024, 3, 12, 14, 30), datetime(2024, 3, 12, 12, 30, tzinfo=timezone.utc)),
            ((2024, 3, 14, 14, 30), datetime(2024, 3, 14, 12, 30, tzinfo=timezone.utc)),
            ((2023, 3, 14, 14, 30), datetime(2023, 3, 14, 12, 30, tzinfo=timezone.utc)),
            ((2024, 11, 1, 14, 30), datetime(2024, 11, 1, 12, 30, tzinfo=timezone.utc)),
            ((2023, 11, 3, 14, 30), datetime(2023, 11, 3, 12, 30, tzinfo=timezone.utc)),
            # Summer (both US & EU DST -> UTC+3 => 15:30 server for 12:30 UTC NFP)
            ((2025, 7, 3, 15, 30), datetime(2025, 7, 3, 12, 30, tzinfo=timezone.utc)),
            ((2025, 8, 1, 15, 30), datetime(2025, 8, 1, 12, 30, tzinfo=timezone.utc)),
            # Winter (both winter -> UTC+2 => 15:30 server for 13:30 UTC NFP)
            ((2024, 12, 6, 15, 30), datetime(2024, 12, 6, 13, 30, tzinfo=timezone.utc)),
        ]
        for srv_tuple, expected_utc in anchors:
            with self.subTest(srv=srv_tuple):
                ep = _srv_epoch(*srv_tuple)
                self.assertEqual(server_epoch_to_utc(ep, "Europe/Nicosia"), expected_utc)
                self.assertEqual(
                    server_epoch_ms_to_utc(ep * 1000 + 250, "Europe/Nicosia"),
                    expected_utc.replace(microsecond=250000),
                )

    def test_eu_dst_transition_weeks_monotonic_and_exact_shift(self):
        # Spring forward: last Sunday of March 2024 = 2024-03-31 01:00 UTC (03:00 -> 04:00 server)
        before_spring = server_epoch_to_utc(_srv_epoch(2024, 3, 31, 2, 0), "Europe/Nicosia")
        after_spring = server_epoch_to_utc(_srv_epoch(2024, 3, 31, 4, 0), "Europe/Nicosia")
        self.assertEqual(before_spring, datetime(2024, 3, 31, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(after_spring, datetime(2024, 3, 31, 1, 0, tzinfo=timezone.utc))
        self.assertLess(before_spring, after_spring)

        # Fall back: last Sunday of October 2024 = 2024-10-27 01:00 UTC (UTC+3 -> UTC+2)
        before_fall = server_epoch_to_utc(_srv_epoch(2024, 10, 27, 2, 0), "Europe/Nicosia")
        after_fall = server_epoch_to_utc(_srv_epoch(2024, 10, 27, 4, 0), "Europe/Nicosia")
        self.assertEqual(before_fall, datetime(2024, 10, 26, 23, 0, tzinfo=timezone.utc))
        self.assertEqual(after_fall, datetime(2024, 10, 27, 2, 0, tzinfo=timezone.utc))
        self.assertLess(before_fall, after_fall)

    def test_us_dst_transition_weeks_monotonic_and_exact_shift(self):
        # 2nd Sunday of March 2024 = 2024-03-10 07:00 UTC (UTC+2 -> UTC+3)
        before_spring = server_epoch_to_utc(_srv_epoch(2024, 3, 10, 8, 0), "EET_US_DST")
        after_spring = server_epoch_to_utc(_srv_epoch(2024, 3, 10, 10, 0), "EET_US_DST")
        self.assertEqual(before_spring, datetime(2024, 3, 10, 6, 0, tzinfo=timezone.utc))
        self.assertEqual(after_spring, datetime(2024, 3, 10, 7, 0, tzinfo=timezone.utc))
        self.assertLess(before_spring, after_spring)

        # 1st Sunday of November 2024 = 2024-11-03 06:00 UTC (UTC+3 -> UTC+2)
        before_fall = server_epoch_to_utc(_srv_epoch(2024, 11, 3, 8, 0), "EET_US_DST")
        after_fall = server_epoch_to_utc(_srv_epoch(2024, 11, 3, 9, 0), "EET_US_DST")
        self.assertEqual(before_fall, datetime(2024, 11, 3, 5, 0, tzinfo=timezone.utc))
        self.assertEqual(after_fall, datetime(2024, 11, 3, 7, 0, tzinfo=timezone.utc))
        self.assertLess(before_fall, after_fall)

    def test_live_offset_detection_and_validation(self):
        now_utc = 1733443200.0  # 2024-12-06 00:00:00 UTC
        # Broker at UTC+2 with 17s tick lag
        self.assertEqual(detect_live_server_offset_sec(int(now_utc) + 7200 - 17, now_utc), 7200)
        # Broker at UTC+3
        self.assertEqual(detect_live_server_offset_sec(int(now_utc) + 10800 + 5, now_utc), 10800)
        # Sanity bound rejection (> 14h)
        with self.assertRaises(ValueError):
            detect_live_server_offset_sec(int(now_utc) + 20 * 3600, now_utc)
        with self.assertRaises(ValueError):
            resolve_server_tz("Invalid/Not_A_Timezone")


if __name__ == "__main__":
    unittest.main()
