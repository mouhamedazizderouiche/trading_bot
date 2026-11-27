import json
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import mt5_quote_bridge as bridge


class BridgeTransportTests(unittest.TestCase):

    def setUp(self):
        self.tick = SimpleNamespace(
            time_msc=1794572929902,
            bid=3894.04,
            ask=3894.36,
        )

        self.timestamp = datetime(
            2026, 11, 13, 12, 28, 49, 902000,
            tzinfo=timezone.utc,
        )

        self.patches = [
            patch.object(bridge, "TOKEN", "T" * 40),
            patch.object(bridge, "API_URL",
                         "http://127.0.0.1:8000/test"),
            patch.object(bridge, "INSTRUMENT", "XAUUSD"),
            patch.object(bridge, "SOURCE", "mt5"),
            patch.object(bridge, "mt5_server_epoch_to_utc",
                         return_value=self.timestamp),
        ]

        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_successful_quote_transmission(self):
        class MockResponse:
            def read(self):
                return b'{"inserted":true}'

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                return False

        response = MockResponse()

        with patch.object(
            bridge,
            "urlopen",
            return_value=response,
        ) as mocked_urlopen:
            result = bridge.send_quote(self.tick)

        self.assertTrue(result)
        mocked_urlopen.assert_called_once()

        request = mocked_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))

        self.assertEqual(payload["instrument"], "XAUUSD")
        self.assertEqual(payload["bid"], "3894.04")
        self.assertEqual(payload["ask"], "3894.36")
        self.assertEqual(payload["source"], "mt5")
        self.assertEqual(
            payload["timestamp"],
            "2026-11-13T12:28:49.902+00:00",
        )
        self.assertEqual(
            request.get_header("X-mt5-bridge-token"),
            "T" * 40,
        )

    def test_redirect_handler_rejects_cross_host_redirect(self):
        request = bridge.Request(
            "http://127.0.0.1:8000/test",
            data=b"{}",
            headers={"X-MT5-Bridge-Token": "T" * 40},
            method="POST",
        )

        handler = bridge.RejectRedirectHandler()
        redirected_request = handler.redirect_request(
            request,
            None,
            307,
            "Temporary Redirect",
            {},
            "https://attacker.example/collect",
        )

        self.assertIsNone(redirected_request)

    def test_http_307_redirect_is_fatal(self):
        error = HTTPError(
            "http://127.0.0.1:8000/test",
            307,
            "Temporary Redirect",
            {"Location": "https://attacker.example/collect"},
            BytesIO(b"Redirect"),
        )

        with patch.object(bridge, "urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "redirect rejected"):
                bridge.send_quote(self.tick)

    def test_http_401_is_fatal(self):
        error = HTTPError(
            "http://127.0.0.1:8000/test",
            401,
            "Unauthorized",
            {},
            BytesIO(b"Unauthorized"),
        )

        with patch.object(
            bridge,
            "urlopen",
            side_effect=error,
        ):
            with self.assertRaises(RuntimeError):
                bridge.send_quote(self.tick)

    def test_http_409_is_permanently_rejected(self):
        error = HTTPError(
            "http://127.0.0.1:8000/test",
            409,
            "Conflict",
            {},
            BytesIO(b"Conflict"),
        )

        with patch.object(
            bridge,
            "urlopen",
            side_effect=error,
        ):
            self.assertIsNone(bridge.send_quote(self.tick))

    def test_http_422_is_permanently_rejected(self):
        error = HTTPError(
            "http://127.0.0.1:8000/test",
            422,
            "Unprocessable Entity",
            {},
            BytesIO(b'{"detail":"Invalid quote"}'),
        )

        with patch.object(
            bridge,
            "urlopen",
            side_effect=error,
        ):
            self.assertIsNone(bridge.send_quote(self.tick))

    def test_accepted_quote_advances_tick_and_resets_backoff(self):
        state = bridge.update_delivery_state(True, 200, 100, 4.0)
        self.assertEqual(state, (200, 1.0, 0.0))

    def test_permanently_rejected_quote_advances_tick_without_retry(self):
        state = bridge.update_delivery_state(None, 200, 100, 4.0)
        self.assertEqual(state, (200, 1.0, 0.0))

    def test_retryable_failure_preserves_tick_and_increases_backoff(self):
        state = bridge.update_delivery_state(False, 200, 100, 4.0)
        self.assertEqual(state, (100, 8.0, 4.0))

    def test_retry_backoff_is_capped_at_thirty_seconds(self):
        state = bridge.update_delivery_state(False, 200, 100, 30.0)
        self.assertEqual(state, (100, 30, 30.0))

    def test_pending_tick_is_fresh_within_three_seconds(self):
        now = self.timestamp + timedelta(seconds=2)

        self.assertTrue(
            bridge.is_pending_tick_fresh(
                self.tick,
                now_utc=now,
                pending_age_seconds=1.0,
            )
        )

    def test_pending_tick_is_rejected_when_broker_timestamp_is_stale(self):
        now = self.timestamp + timedelta(seconds=4)

        self.assertFalse(
            bridge.is_pending_tick_fresh(
                self.tick,
                now_utc=now,
                pending_age_seconds=1.0,
            )
        )

    def test_pending_tick_is_rejected_when_timestamp_is_too_far_in_future(self):
        now = self.timestamp - timedelta(seconds=3)

        self.assertFalse(
            bridge.is_pending_tick_fresh(
                self.tick,
                now_utc=now,
                pending_age_seconds=0.5,
            )
        )

    def test_pending_tick_is_rejected_after_monotonic_lifetime(self):
        self.assertFalse(
            bridge.is_pending_tick_fresh(
                self.tick,
                now_utc=self.timestamp,
                pending_age_seconds=3.1,
            )
        )

    def test_run_retries_the_exact_same_tick_after_transient_failure(self):
        connected_terminal = SimpleNamespace(connected=True)

        with (
            patch.object(bridge, "validate_configuration"),
            patch.object(bridge, "initialize_terminal", return_value=True),
            patch.object(
                bridge.mt5,
                "terminal_info",
                return_value=connected_terminal,
            ),
            patch.object(
                bridge.mt5,
                "symbol_info_tick",
                return_value=self.tick,
            ) as mocked_tick,
            patch.object(
                bridge.mt5,
                "shutdown",
            ),
            patch.object(bridge, "is_pending_tick_fresh", return_value=True),
            patch.object(
                bridge,
                "send_quote",
                side_effect=[False, KeyboardInterrupt],
            ) as mocked_send,
            patch.object(bridge.time, "monotonic", side_effect=[10, 10, 10.1, 10.1]),
            patch.object(bridge.time, "sleep"),
        ):
            with self.assertRaises(KeyboardInterrupt):
                bridge.run()

        self.assertEqual(mocked_tick.call_count, 1)
        self.assertEqual(mocked_send.call_count, 2)
        self.assertIs(
            mocked_send.call_args_list[0].args[0],
            self.tick,
        )
        self.assertIs(
            mocked_send.call_args_list[1].args[0],
            self.tick,
        )

    def test_network_failure_is_retryable(self):
        from urllib.error import URLError

        with patch.object(
            bridge,
            "urlopen",
            side_effect=URLError("Network unavailable"),
        ):
            self.assertFalse(bridge.send_quote(self.tick))

    def test_request_timeout_is_retryable(self):
        with patch.object(
            bridge,
            "urlopen",
            side_effect=TimeoutError("Request timed out"),
        ):
            self.assertFalse(bridge.send_quote(self.tick))

    def test_http_500_is_retryable(self):
        error = HTTPError(
            "http://127.0.0.1:8000/test",
            500,
            "Internal Server Error",
            {},
            BytesIO(b"Server error"),
        )

        with patch.object(
            bridge,
            "urlopen",
            side_effect=error,
        ):
            self.assertFalse(bridge.send_quote(self.tick))

    def test_loopback_http_url_is_allowed(self):
        for url in (
            "http://127.0.0.1:8000/quotes",
            "http://localhost:8000/quotes",
            "http://[::1]:8000/quotes",
        ):
            with self.subTest(url=url):
                with patch.object(bridge, "API_URL", url):
                    bridge.validate_configuration()

    def test_remote_http_url_is_rejected(self):
        with patch.object(
            bridge,
            "API_URL",
            "http://example.com/api/quotes",
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTPS"):
                bridge.validate_configuration()

    def test_remote_https_url_is_allowed(self):
        with patch.object(
            bridge,
            "API_URL",
            "https://example.com/api/quotes",
        ):
            bridge.validate_configuration()

    def test_embedded_url_credentials_are_rejected(self):
        with patch.object(
            bridge,
            "API_URL",
            "https://user:password@example.com/api/quotes",
        ):
            with self.assertRaisesRegex(RuntimeError, "credentials"):
                bridge.validate_configuration()

    def test_malformed_url_port_is_rejected(self):
        with patch.object(
            bridge,
            "API_URL",
            "https://example.com:invalid/api/quotes",
        ):
            with self.assertRaisesRegex(RuntimeError, "malformed"):
                bridge.validate_configuration()

    def test_unsupported_url_scheme_is_rejected(self):
        with patch.object(
            bridge,
            "API_URL",
            "ftp://example.com/api/quotes",
        ):
            with self.assertRaises(RuntimeError):
                bridge.validate_configuration()

    def test_invalid_token_configuration_is_rejected(self):
        with patch.object(bridge, "TOKEN", "short"):
            with self.assertRaises(RuntimeError):
                bridge.validate_configuration()

    def test_invalid_poll_interval_is_rejected(self):
        with patch.object(bridge, "POLL_INTERVAL", 10):
            with self.assertRaises(RuntimeError):
                bridge.validate_configuration()


if __name__ == "__main__":
    unittest.main()



