"""The live hub: batching, area filtering and slow-client behaviour (no I/O, no Docker)."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from harbor_api.kafka_feed import consume, position_item, static_item
from harbor_api.live import Client, LiveHub, Rate

BOX = (-46.45, -24.10, -46.20, -23.85)  # Santos
HELSINKI = (23.0, 59.6, 28.0, 60.6)


def pos(mmsi: int, t: int, lat: float = -23.98, lon: float = -46.30, **kw: Any) -> dict[str, Any]:
    return {
        "mmsi": mmsi,
        "lat": lat,
        "lon": lon,
        "sog": 10.0,
        "cog": 90.0,
        "hdg": 90,
        "st": 0,
        "t": t,
        **kw,
    }


def subscribed(hub: LiveHub, box: tuple[float, float, float, float] = BOX) -> Client:
    client = Client()
    client.bbox = box
    hub.register(client)
    return client


def test_only_the_newest_position_of_each_vessel_is_sent() -> None:
    hub, client = LiveHub(), None
    client = subscribed(hub)
    for t in range(100, 110):  # ten messages for the same vessel inside one flush window
        hub.ingest_position(pos(1, t, lon=-46.30 + t / 1e5))
    hub.ingest_position(pos(2, 100))

    assert hub.flush() == 2
    frame, _ = client.take()
    assert frame is not None and frame["type"] == "positions"
    by_mmsi = {i["mmsi"]: i for i in frame["items"]}
    assert set(by_mmsi) == {1, 2} and by_mmsi[1]["t"] == 109


def test_an_older_message_never_replaces_a_newer_one() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    hub.ingest_position(pos(1, 200, lat=-23.90))
    hub.ingest_position(pos(1, 100, lat=-23.99))  # arrives late
    hub.flush()
    frame, _ = client.take()
    assert frame is not None and frame["items"][0]["t"] == 200


def test_each_client_gets_only_the_vessels_inside_its_own_box() -> None:
    hub = LiveHub()
    santos, finland = subscribed(hub, BOX), subscribed(hub, HELSINKI)
    hub.ingest_position(pos(1, 100))  # Santos
    hub.ingest_position(pos(2, 100, lat=60.15, lon=24.95))  # Helsinki
    hub.flush()

    santos_frame, _ = santos.take()
    finland_frame, _ = finland.take()
    assert santos_frame is not None and [i["mmsi"] for i in santos_frame["items"]] == [1]
    assert finland_frame is not None and [i["mmsi"] for i in finland_frame["items"]] == [2]


def test_a_client_without_a_subscription_or_without_vessels_gets_nothing() -> None:
    hub = LiveHub()
    silent, empty = Client(), subscribed(hub, HELSINKI)
    hub.register(silent)
    hub.ingest_position(pos(1, 100))
    hub.flush()
    assert silent.take()[0] is None and empty.take()[0] is None
    assert hub.flush() == 0  # nothing pending any more


def test_a_slow_client_skips_frames_instead_of_queueing_them() -> None:
    hub = LiveHub()
    slow, fast = subscribed(hub), subscribed(hub)
    for second in range(5):
        hub.ingest_position(pos(1, 100 + second))
        hub.flush()
        fast.take()  # the fast client keeps reading

    assert slow.dropped == 4  # four frames were overwritten before it read anything
    frame, _ = slow.take()
    assert frame is not None and frame["items"][0]["t"] == 104  # it jumps to the latest
    assert fast.dropped == 0  # and it did not slow the other client down


def test_static_data_is_sent_once_per_vessel_and_survives_a_dropped_frame() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    hub.ingest_static({"mmsi": 1, "name": "MSC", "grp": "cargo", "len": 300})

    hub.ingest_position(pos(1, 100))
    hub.flush()
    hub.ingest_position(pos(1, 101))
    hub.flush()  # the first frame was never read: dropped, but its static item must not be lost
    frame, statics = client.take()
    assert frame is not None and frame["items"][0]["t"] == 101
    assert [s["name"] for s in statics] == ["MSC"]

    hub.ingest_position(pos(1, 102))
    hub.flush()
    assert client.take()[1] == []  # already known: not repeated


def test_static_data_arriving_later_is_sent_with_the_next_frame() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    hub.ingest_position(pos(1, 100))
    hub.flush()
    assert client.take()[1] == []  # nothing known yet
    hub.ingest_static({"mmsi": 1, "name": "LATE", "grp": None, "len": None})
    hub.ingest_position(pos(1, 101))
    hub.flush()
    assert [s["name"] for s in client.take()[1]] == ["LATE"]


def test_frame_timestamp_format() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    hub.ingest_position(pos(1, 100))
    hub.flush(now=datetime(2026, 12, 9, 11, 32, 11, tzinfo=UTC))
    frame, _ = client.take()
    assert frame is not None and frame["ts"] == "2026-12-09T11:32:11Z"


async def test_the_flusher_runs_on_a_timer_and_stops_cleanly() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    stop = asyncio.Event()
    task = asyncio.create_task(hub.run_flusher(stop, flush_ms=50))
    hub.ingest_position(pos(1, 100))
    await asyncio.wait_for(client.event.wait(), timeout=2)
    stop.set()
    await asyncio.wait_for(task, timeout=2)


def test_rate_is_a_sliding_window() -> None:
    rate = Rate(window_s=10)
    for second in range(10):
        rate.add(5, now=1000 + second)
    assert rate.per_second(now=1009) == 5.0
    assert rate.per_second(now=1015) == pytest.approx(2.0)  # only the last 4 seconds remain
    assert rate.per_second(now=1100) == 0.0


# -- Kafka events -> hub items ----------------------------------------------------------------


def event(**payload: Any) -> dict[str, Any]:
    return {"mmsi": 710000001, "occurred_at": "2026-12-09T11:32:10.500Z", "payload": payload}


def test_position_event_becomes_a_compact_wire_item() -> None:
    item = position_item(
        event(lat=-23.98, lon=-46.3, sog_kn=11.2, cog_deg=312.5, heading_deg=310, nav_status=0)
    )
    assert item == {
        "mmsi": 710000001, "lat": -23.98, "lon": -46.3, "sog": 11.2, "cog": 312.5, "hdg": 310,
        "st": 0, "t": 1796815930,
    }  # fmt: skip


def test_static_event_becomes_a_compact_wire_item() -> None:
    assert static_item(event(name="MSC", ship_type_group="cargo", length_m=300.0)) == {
        "mmsi": 710000001, "name": "MSC", "grp": "cargo", "len": 300.0,
    }  # fmt: skip


class FakeConsumer:
    def __init__(self, values: list[bytes]) -> None:
        self._values = values

    def __aiter__(self) -> "FakeConsumer":
        return self

    async def __anext__(self) -> Any:
        if not self._values:
            raise StopAsyncIteration
        value = self._values.pop(0)
        return type("Msg", (), {"value": value})()


async def test_a_malformed_message_is_skipped_and_the_feed_continues() -> None:
    import json

    good = json.dumps(
        event(lat=-23.98, lon=-46.3, sog_kn=1.0, cog_deg=1.0, heading_deg=1, nav_status=0)
    ).encode()
    hub = LiveHub()
    client = subscribed(hub)
    await consume(FakeConsumer([b"{not json", b'{"mmsi": 1}', good]), hub, "vessel.position.v1")
    hub.flush()
    frame, _ = client.take()
    assert frame is not None and len(frame["items"]) == 1


# -- alerts ------------------------------------------------------------------------------------


def alert(severity: str = "high", change: str = "opened") -> dict[str, Any]:
    return {"id": "a1", "type": "collision_risk", "severity": severity, "change": change, "mmsi": 1}


def test_an_alert_reaches_every_client_immediately_regardless_of_their_area() -> None:
    hub = LiveHub()
    santos, finland = subscribed(hub, BOX), subscribed(hub, HELSINKI)
    hub.ingest_alert(alert())  # no flush needed
    assert [a["id"] for a in santos.take_alerts()] == ["a1"]
    assert [a["id"] for a in finland.take_alerts()] == ["a1"]
    assert santos.event.is_set()


def test_alerts_are_queued_not_overwritten_when_a_client_is_slow() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    for i in range(5):
        hub.ingest_alert({**alert(), "id": f"a{i}"})
    assert [a["id"] for a in client.take_alerts()] == [f"a{i}" for i in range(5)]
    assert client.take_alerts() == []


def test_the_alert_queue_is_bounded() -> None:
    hub = LiveHub()
    client = subscribed(hub)
    for i in range(500):
        hub.ingest_alert({**alert(), "id": f"a{i}"})
    taken = client.take_alerts()
    assert len(taken) == 200 and taken[-1]["id"] == "a499"  # the newest are kept


def test_alert_event_becomes_a_compact_wire_item() -> None:
    from harbor_api.kafka_feed import alert_item

    item = alert_item(
        {
            "payload": {
                "alert_id": "x", "dedup_key": "cpa:1:2", "type": "collision_risk",
                "severity": "high", "state": "open", "change": "opened", "mmsi": 1,
                "other_mmsi": 2, "zone_id": None, "data": {"cpa_nm": 0.1},
                "opened_at": "2026-12-09T12:00:00.000Z", "updated_at": "2026-12-09T12:00:00.000Z",
            }
        }
    )  # fmt: skip
    assert item["id"] == "x" and item["change"] == "opened" and "dedup_key" not in item


def test_alert_updates_are_not_pushed_only_opened_and_closed() -> None:
    hub = LiveHub()
    client = Client()
    hub.register(client)
    hub.ingest_alert(alert(change="updated"))
    assert client.take_alerts() == []
    hub.ingest_alert(alert(change="opened"))
    hub.ingest_alert(alert(change="closed"))
    assert [a["change"] for a in client.take_alerts()] == ["opened", "closed"]
