from datetime import datetime, timezone
import unittest

from broker_time import mt5_server_epoch_to_utc


class BrokerTimeTests(unittest.TestCase):

    def test_winter_gmt_plus_two(self):
        reference = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
        server_epoch = int(
            datetime(2026, 1, 15, 14, tzinfo=timezone.utc).timestamp() * 1000
        )

        result = mt5_server_epoch_to_utc(server_epoch, reference)

        self.assertEqual(result, reference)

    def test_summer_gmt_plus_three(self):
        reference = datetime(2026, 7, 15, 9, tzinfo=timezone.utc)
        server_epoch = int(
            datetime(2026, 7, 15, 12, tzinfo=timezone.utc).timestamp() * 1000
        )

        result = mt5_server_epoch_to_utc(server_epoch, reference)

        self.assertEqual(result, reference)

    def test_naive_reference_is_rejected(self):
        with self.assertRaises(ValueError):
            mt5_server_epoch_to_utc(
                1794511008000,
                datetime(2026, 11, 12, 17),
            )

    def test_invalid_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            mt5_server_epoch_to_utc(0)


if __name__ == "__main__":
    unittest.main()
