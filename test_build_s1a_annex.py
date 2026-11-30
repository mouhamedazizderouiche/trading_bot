import unittest
from unittest.mock import patch
from datetime import datetime, timezone
import importlib.util

SCRIPT = str(__import__("pathlib").Path(__file__).resolve().with_name("build_s1a_annex_corrected.py"))
spec = importlib.util.spec_from_file_location("s1a", SCRIPT)
s1a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s1a)

class FakeMT5:
    pass

class S1ATests(unittest.TestCase):
    def test_b2_window_uses_first_missing_and_first_after(self):
        # Last existing candle is 21:55 (outside); first missing is 22:00; first after is 23:00.
        t0 = int(datetime(2025, 6, 23, 21, 55, tzinfo=timezone.utc).timestamp())
        t1 = int(datetime(2025, 6, 23, 23, 0, tzinfo=timezone.utc).timestamp())
        gaps = s1a.build_inventory(__import__('numpy').array([t0, t1], dtype='int64'))
        self.assertEqual(len(gaps), 1)
        g = gaps[0]
        self.assertEqual(g["last_candle_tod_s"], 21*3600 + 55*60)
        self.assertEqual(g["gap_start_tod_s"], 22*3600)
        self.assertEqual(g["gap_end_tod_s"], 23*3600)
        self.assertTrue(g["b2_candidate"])

    def test_b2_motif_uses_last_existing_candle_time(self):
        g = {"b1": False, "b2_candidate": True, "last_candle_tod_s": 21*3600+55*60,
             "delta_seconds": 3900}
        old = s1a.B2_MOTIFS
        try:
            s1a.B2_MOTIFS = [(21*3600+55*60, 3900)]
            self.assertEqual(s1a.temporal_class(g), "B2")
        finally:
            s1a.B2_MOTIFS = old

    def test_recoverable_candle_overrides_other_rates_failure(self):
        # Two missing buckets. First bucket: a rate is recovered; second: request unavailable.
        g = {"gap_id":"Gtest", "t0":0, "t1":900, "missing_m5_bars":2,
             "b1":False, "b2_candidate":False, "last_candle_tod_s":0, "delta_seconds":900}
        with patch.object(s1a, "valid_tick_buckets", return_value=({0: 3}, None)), \
             patch.object(s1a, "rates_range_n", side_effect=[1, 1, None, None]), \
             patch.object(s1a, "rates_from_n", side_effect=[0, 0, None, None]):
            s1a.verify_gap(FakeMT5(), g)
        self.assertTrue(g["m5_recuperable"])
        self.assertEqual(g["classification"], "STOP_M5_RECUPERABLE")
        self.assertEqual(g["tick_status"], "DONE_TICKS_FOUND")

    def test_rates_unavailable_without_recovered_candle_is_not_class_c(self):
        g = {"gap_id":"Gtest", "t0":0, "t1":600, "missing_m5_bars":1,
             "b1":False, "b2_candidate":False, "last_candle_tod_s":0, "delta_seconds":600}
        with patch.object(s1a, "valid_tick_buckets", return_value=({0: 3}, None)), \
             patch.object(s1a, "rates_range_n", side_effect=[None, 0]), \
             patch.object(s1a, "rates_from_n", side_effect=[0, 0]):
            s1a.verify_gap(FakeMT5(), g)
        self.assertEqual(g["m5_recuperable"], "UNKNOWN")
        self.assertEqual(g["rates_unstable"], "UNKNOWN")
        self.assertEqual(g["tick_status"], "UNAVAILABLE")
        self.assertNotEqual(g["classification"], "C")
        self.assertFalse(g["c_exclue"])

    def test_tick_request_unavailable_marks_m5_not_tested(self):
        g = {
            "gap_id": "Gtest",
            "t0": 0,
            "t1": 600,
            "missing_m5_bars": 1,
            "b1": False,
            "b2_candidate": False,
            "last_candle_tod_s": 0,
            "delta_seconds": 600,
        }

        with patch.object(
            s1a, "valid_tick_buckets",
            return_value=(None, "tick request unavailable")
        ):
            s1a.verify_gap(FakeMT5(), g)

        self.assertEqual(g["tick_status"], "UNAVAILABLE")
        self.assertEqual(g["m5_recuperable"], "NOT_TESTED")
        self.assertEqual(g["rates_unstable"], "NOT_TESTED")
        self.assertFalse(g["c_exclue"])

    def test_successful_empty_rates_means_no_recoverable_candle(self):
        g = {
            "gap_id": "Gtest",
            "t0": 0,
            "t1": 600,
            "missing_m5_bars": 1,
            "b1": False,
            "b2_candidate": False,
            "last_candle_tod_s": 0,
            "delta_seconds": 600,
        }

        with patch.object(
            s1a, "valid_tick_buckets",
            return_value=({}, None)
        ), patch.object(
            s1a, "rates_range_n",
            side_effect=[0, 0]
        ), patch.object(
            s1a, "rates_from_n",
            side_effect=[0, 0]
        ):
            s1a.verify_gap(FakeMT5(), g)

        self.assertFalse(g["m5_recuperable"])
        self.assertFalse(g["rates_unstable"])
        self.assertEqual(g["tick_status"], "DONE_NO_TICKS_FOUND")
        self.assertTrue(g["c_exclue"])

if __name__ == "__main__":
    unittest.main(verbosity=2)

