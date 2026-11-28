from datetime import datetime, timezone
import unittest

from mt5_time import mt5_epoch_ms_to_utc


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


if __name__ == "__main__":
    unittest.main()