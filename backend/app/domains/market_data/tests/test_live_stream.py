import asyncio

from app.domains.market_data.services.live_stream import MarketDataBroadcaster


def test_broadcaster_delivers_matching_events_and_cleans_up():
    async def _run():
        broadcaster = MarketDataBroadcaster(max_queue_size=2)

        async with broadcaster.subscribe(instrument="XAUUSD", source="mt5") as queue:
            count_other = broadcaster.publish(
                instrument="EURUSD",
                source="mt5",
                event_type="quote",
                payload={"bid": "1.10"},
            )
            assert count_other == 0
            assert queue.empty()

            count_hit = broadcaster.publish(
                instrument="xauusd",
                source="mt5",
                event_type="quote",
                payload={"bid": "3770.10"},
            )
            assert count_hit == 1
            evt = await asyncio.wait_for(queue.get(), timeout=1.0)
            assert evt.event_type == "quote"
            assert evt.payload["bid"] == "3770.10"

        # After unsubscribe, no subscribers remain.
        assert (
            broadcaster.publish(
                instrument="XAUUSD",
                source="mt5",
                event_type="quote",
                payload={"bid": "3770.20"},
            )
            == 0
        )

    asyncio.run(_run())


def test_broadcaster_drops_oldest_when_subscriber_queue_is_full():
    async def _run():
        broadcaster = MarketDataBroadcaster(max_queue_size=2)

        async with broadcaster.subscribe(instrument="XAUUSD", source="mt5") as queue:
            for idx in (1, 2, 3):
                broadcaster.publish(
                    instrument="XAUUSD",
                    source="mt5",
                    event_type="quote",
                    payload={"seq": idx},
                )

            first = await asyncio.wait_for(queue.get(), timeout=1.0)
            second = await asyncio.wait_for(queue.get(), timeout=1.0)
            assert [first.payload["seq"], second.payload["seq"]] == [2, 3]
            assert queue.empty()

    asyncio.run(_run())
