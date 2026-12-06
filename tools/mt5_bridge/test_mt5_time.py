from datetime import datetime, timezone
import unittest

from mt5_time import (
    detect_live_server_offset_sec,
    mt5_epoch_ms_to_utc,
    resolve_live_tick_utc,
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

    def test_auto_detection_stale_weekend_tick_and_implausible_offset_fallback(self):
        # Fresh live tick during winter (UTC+2) -> AUTO_LIVE
        now_utc = float(_srv_epoch(2024, 12, 6, 13, 30))
        fresh_tick_ms = (_srv_epoch(2024, 12, 6, 15, 30) - 8) * 1000 + 123
        utc_dt, off, mode = resolve_live_tick_utc(
            fresh_tick_ms,
            now_utc_epoch=now_utc,
            configured_tz="AUTO",
            fallback_tz="Europe/Nicosia",
        )
        self.assertEqual(mode, "AUTO_LIVE")
        self.assertEqual(off, 7200)
        self.assertEqual(utc_dt, datetime(2024, 12, 6, 13, 29, 52, 123000, tzinfo=timezone.utc))

        # Stale weekend tick (Sunday 18:00 UTC reading Friday 23:55 server = 21:55 UTC, 44h old!)
        weekend_now = float(_srv_epoch(2024, 12, 8, 18, 0))
        friday_tick_ms = _srv_epoch(2024, 12, 6, 23, 55) * 1000
        utc_dt, off, mode = resolve_live_tick_utc(
            friday_tick_ms,
            now_utc_epoch=weekend_now,
            configured_tz="AUTO",
            fallback_tz="Europe/Nicosia",
        )
        self.assertEqual(mode, "FALLBACK_STALE_TICK:Europe/Nicosia")
        self.assertEqual(off, 7200)
        self.assertEqual(utc_dt, datetime(2024, 12, 6, 21, 55, tzinfo=timezone.utc))

        # Implausible offset (+20h ahead of UTC) -> falls back to configured tz
        implausible_ms = (_srv_epoch(2024, 12, 6, 13, 30) + 20 * 3600) * 1000
        _, _, mode_imp = resolve_live_tick_utc(
            implausible_ms,
            now_utc_epoch=now_utc,
            configured_tz="AUTO",
            fallback_tz="Europe/Nicosia",
        )
        self.assertTrue(mode_imp.startswith("FALLBACK_"))

        # Stale residual directly in detect_live_server_offset_sec (10 min off 30-min grid)
        with self.assertRaises(ValueError):
            detect_live_server_offset_sec(int(now_utc) + 7200 - 600, now_utc, max_tick_age_sec=300)

    def test_eu_dst_vs_us_dst_differ_in_late_march_and_late_oct_early_nov(self):
        # Late March 2024 (between US DST Mar 10 and EU DST Mar 31):
        # US DST is already UTC+3, EU DST is still UTC+2 -> 1 hour difference!
        mar_srv = _srv_epoch(2024, 3, 18, 14, 30)
        eu_mar = server_epoch_to_utc(mar_srv, "Europe/Nicosia")
        us_mar = server_epoch_to_utc(mar_srv, "EET_US_DST")
        self.assertEqual(eu_mar, datetime(2024, 3, 18, 12, 30, tzinfo=timezone.utc))
        self.assertEqual(us_mar, datetime(2024, 3, 18, 11, 30, tzinfo=timezone.utc))
        self.assertEqual(int((eu_mar - us_mar).total_seconds()), 3600)

        # Late October / early November 2024 (between EU DST end Oct 27 and US DST end Nov 3):
        # EU DST is already UTC+2, US DST is still UTC+3 -> 1 hour difference!
        for d_tuple in ((2024, 10, 30, 14, 30), (2024, 11, 1, 14, 30)):
            with self.subTest(date=d_tuple):
                srv = _srv_epoch(*d_tuple)
                eu_dt = server_epoch_to_utc(srv, "Europe/Nicosia")
                us_dt = server_epoch_to_utc(srv, "EET_US_DST")
                self.assertEqual(int((eu_dt - us_dt).total_seconds()), 3600)

    def test_spring_forward_gap_and_fall_back_repeated_hour(self):
        # EU spring-forward gap: 2024-03-31 03:00-03:59 server time does not exist in EET/EEST.
        # At 03:30 server, cand_utc3 = 00:30 UTC (< 01:00 UTC dst_start) -> deterministically maps to UTC+2 (01:30 UTC),
        # while 04:00 server -> 01:00 UTC (UTC+3). Documented non-crashing deterministic behavior.
        gap_dt = server_epoch_to_utc(_srv_epoch(2024, 3, 31, 3, 30), "Europe/Nicosia")
        self.assertEqual(gap_dt, datetime(2024, 3, 31, 1, 30, tzinfo=timezone.utc))

        # EU fall-back repeated hour: 2024-10-27 03:00-03:59 server occurs twice (00:xx UTC at +3, 01:xx UTC at +2).
        # Deterministic resolution: cand_utc3 = 00:30 UTC (< 01:00 UTC dst_end) -> resolves to first occurrence (00:30 UTC),
        # while 04:00 server -> 02:00 UTC (standard time UTC+2).
        rep_dt = server_epoch_to_utc(_srv_epoch(2024, 10, 27, 3, 30), "Europe/Nicosia")
        post_rep_dt = server_epoch_to_utc(_srv_epoch(2024, 10, 27, 4, 0), "Europe/Nicosia")
        self.assertEqual(rep_dt, datetime(2024, 10, 27, 0, 30, tzinfo=timezone.utc))
        self.assertEqual(post_rep_dt, datetime(2024, 10, 27, 2, 0, tzinfo=timezone.utc))
        self.assertLess(rep_dt, post_rep_dt)

        # US fall-back repeated hour: 2024-11-03 08:30 server (cand_utc3 = 05:30 UTC < 06:00 UTC dst_end -> 05:30 UTC),
        # and 09:00 server -> 07:00 UTC (UTC+2).
        us_rep = server_epoch_to_utc(_srv_epoch(2024, 11, 3, 8, 30), "EET_US_DST")
        us_post = server_epoch_to_utc(_srv_epoch(2024, 11, 3, 9, 0), "EET_US_DST")
        self.assertEqual(us_rep, datetime(2024, 11, 3, 5, 30, tzinfo=timezone.utc))
        self.assertEqual(us_post, datetime(2024, 11, 3, 7, 0, tzinfo=timezone.utc))
        self.assertLess(us_rep, us_post)


if __name__ == "__main__":
    unittest.main()
