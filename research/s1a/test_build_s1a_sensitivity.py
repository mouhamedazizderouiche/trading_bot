import unittest
import pandas as pd

from build_s1a_sensitivity import safe_pct, summarize_actions


class TestS1ASensitivity(unittest.TestCase):
    def test_percentage_suppressed_below_gap_threshold(self):
        self.assertIsNone(safe_pct(10, 100, 4, 30))

    def test_percentage_suppressed_below_signal_threshold(self):
        self.assertIsNone(safe_pct(10, 100, 5, 19))

    def test_percentage_allowed_at_both_thresholds(self):
        self.assertEqual(safe_pct(20, 100, 5, 20), 20.0)

    def test_group_summary_counts_buy_sell_hold(self):
        frame = pd.DataFrame([
            {"partition": "training", "classification": "B2",
             "gap_id": "g1", "action": "BUY"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g1", "action": "HOLD"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g2", "action": "SELL"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g2", "action": "HOLD"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g3", "action": "BUY"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g3", "action": "HOLD"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g4", "action": "SELL"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g4", "action": "HOLD"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g5", "action": "BUY"},
            {"partition": "training", "classification": "B2",
             "gap_id": "g5", "action": "HOLD"},
        ])
        result = summarize_actions(frame, ["partition", "classification"])
        row = result.iloc[0]
        self.assertEqual(int(row["n_gaps"]), 5)
        self.assertEqual(int(row["n_observations"]), 10)
        self.assertEqual(int(row["buy"]), 3)
        self.assertEqual(int(row["sell"]), 2)
        self.assertEqual(int(row["hold"]), 5)
        # Percentages remain suppressed because only five directional
        # signals are present, below the minimum of twenty.
        self.assertTrue(pd.isna(row["buy_pct"]))


if __name__ == "__main__":
    unittest.main()
