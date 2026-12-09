import asyncio
import json
import random
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import SecretStr
from websockets.asyncio.server import ServerConnection, serve

from harbor_common.contracts import validate_event
from harbor_ingestor.aisstream import (
    AisStreamClient,
    backoff_delay,
    parse_message,
    parse_time_utc,
    subscription,
)
from harbor_ingestor.pipeline import to_envelope

BBOX = (-24.10, -46.45, -23.85, -46.20)  # south, west, north, east

POSITION: dict[str, Any] = {
    "MessageType": "PositionReport",
    "MetaData": {
        "MMSI": 259000420,
        "ShipName": "AUGUSTSON",
        "latitude": -23.98,
        "longitude": -46.3,
        "time_utc": "2026-12-09 11:32:10.123456 +0000 UTC",
    },
    "Message": {
        "PositionReport": {
            "Cog": 308,
            "Latitude": -23.98,
            "Longitude": -46.3,
            "MessageID": 1,
            "NavigationalStatus": 0,
            "Sog": 10.1,
            "Timestamp": 31,
            "TrueHeading": 235,
            "UserID": 259000420,
            "Valid": True,
        }
    },
}

STATIC: dict[str, Any] = {
    "MessageType": "ShipStaticData",
    "MetaData": {"MMSI": 259000420, "time_utc": "2026-12-09 11:33:00.000000 +0000 UTC"},
    "Message": {
        "ShipStaticData": {
            "CallSign": "LDWQ",
            "Destination": "BRSSZ",
            "ImoNumber": 9321483,
            "MessageID": 5,
            "Name": "AUGUSTSON",
            "Type": 70,
            "UserID": 259000420,
            "Valid": True,
        }
    },
}

NOW = datetime(2026, 12, 9, 15, 0, 0, tzinfo=UTC)


# -- parsing -------------------------------------------------------------------------------


def test_position_report_is_parsed_from_the_documented_fields() -> None:
    message = parse_message(POSITION)
    assert message is not None
    assert (message.mmsi, message.msg_type) == (259000420, "PositionReport")
    assert (message.lat, message.lon) == (-23.98, -46.3)
    assert message.occurred_at == datetime(2026, 12, 9, 11, 32, 10, 123456, tzinfo=UTC)
    assert message.raw is POSITION


def test_static_data_has_no_position() -> None:
    message = parse_message(STATIC)
    assert message is not None
    assert message.msg_type == "ShipStaticData"
    assert (message.lat, message.lon) == (None, None)


def test_a_parsed_message_becomes_a_valid_aisstream_event() -> None:
    for frame in (POSITION, STATIC):
        message = parse_message(frame)
        assert message is not None
        envelope = to_envelope(message, "aisstream")
        assert envelope.source == "aisstream"
        validate_event(envelope.to_dict())


def test_the_same_frame_parsed_twice_has_the_same_event_id() -> None:
    first, second = parse_message(POSITION), parse_message(POSITION)
    assert first is not None and second is not None
    assert to_envelope(first, "aisstream").event_id == to_envelope(second, "aisstream").event_id


def test_message_types_we_do_not_use_are_ignored() -> None:
    assert parse_message({**POSITION, "MessageType": "AidsToNavigationReport"}) is None
    assert parse_message({"MessageType": "StandardClassBPositionReport"}) is None


@pytest.mark.parametrize(
    "broken",
    [
        {"MessageType": "PositionReport"},
        {"MessageType": "PositionReport", "Message": {}},
        {"MessageType": "PositionReport", "Message": {"PositionReport": "nope"}},
        {"MessageType": "PositionReport", "Message": {"PositionReport": {"UserID": 1}}},
        {
            "MessageType": "PositionReport",
            "Message": {"PositionReport": {"UserID": 1, "Latitude": "x", "Longitude": 2}},
        },
        {
            "MessageType": "PositionReport",
            "Message": {"PositionReport": {"UserID": 0, "Latitude": 1, "Longitude": 2}},
        },
        {
            "MessageType": "PositionReport",
            "Message": {"PositionReport": {"UserID": True, "Latitude": 1, "Longitude": 2}},
        },
    ],
)
def test_malformed_frames_are_dropped_not_raised(broken: dict[str, Any]) -> None:
    assert parse_message(broken) is None


def test_mmsi_falls_back_to_metadata() -> None:
    frame = json.loads(json.dumps(POSITION))
    del frame["Message"]["PositionReport"]["UserID"]
    message = parse_message(frame)
    assert message is not None and message.mmsi == 259000420


@pytest.mark.parametrize("meta", [None, {}, {"time_utc": None}, {"time_utc": "yesterday"}])
def test_missing_or_garbled_time_falls_back_to_arrival_time(meta: Any) -> None:
    frame = json.loads(json.dumps(POSITION))
    frame["MetaData"] = meta
    message = parse_message(frame, now=lambda: NOW)
    assert message is not None and message.occurred_at == NOW


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "2026-12-09 11:32:10.123456 +0000 UTC",
            datetime(2026, 12, 9, 11, 32, 10, 123456, tzinfo=UTC),
        ),
        ("2026-12-09 11:32:10.5 +0000 UTC", datetime(2026, 12, 9, 11, 32, 10, 500000, tzinfo=UTC)),
        ("2026-12-09 11:32:10 +0000 UTC", datetime(2026, 12, 9, 11, 32, 10, tzinfo=UTC)),
        (
            "2026-12-09 11:32:10.123456789 +0000 UTC",
            datetime(2026, 12, 9, 11, 32, 10, 123456, tzinfo=UTC),
        ),
        ("2026-13-45 11:32:10 +0000 UTC", None),
        ("", None),
        (None, None),
        (12345, None),
    ],
)
def test_time_utc_parsing(text: object, expected: datetime | None) -> None:
    assert parse_time_utc(text) == expected


def test_subscription_message_shape() -> None:
    sub = subscription("my-key", BBOX)
    assert sub == {
        "APIKey": "my-key",
        "BoundingBoxes": [[[-23.85, -46.45], [-24.10, -46.20]]],
        "FilterMessageTypes": ["PositionReport", "ShipStaticData"],
    }


# -- backoff -------------------------------------------------------------------------------


def test_backoff_grows_exponentially_and_stays_within_its_jitter_band() -> None:
    rng = random.Random(1)
    for attempt, ceiling in enumerate([1, 2, 4, 8, 16, 32, 60, 60, 60]):
        for _ in range(50):
            delay = backoff_delay(attempt, base=1.0, cap=60.0, rng=rng)
            assert ceiling / 2 <= delay <= ceiling


def test_backoff_never_exceeds_the_cap_even_for_huge_attempt_counts() -> None:
    assert backoff_delay(10_000, base=1.0, cap=60.0, rng=random.Random(1)) <= 60.0


# -- client against a fake AISStream server ------------------------------------------------


@asynccontextmanager
async def fake_server(handler: Any) -> AsyncIterator[str]:
    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield f"ws://127.0.0.1:{port}"


def make_client(
    url: str, stop: asyncio.Event, sleeps: list[float] | None = None, stop_after: int = 99
) -> AisStreamClient:
    recorded = sleeps if sleeps is not None else []

    async def fake_sleep(delay: float) -> None:
        recorded.append(delay)
        if len(recorded) >= stop_after:
            stop.set()

    return AisStreamClient(
        api_key=SecretStr("test-key"),
        bbox=BBOX,
        stop=stop,
        url=url,
        rng=random.Random(7),
        sleep=fake_sleep,
    )


async def test_client_subscribes_and_decodes_binary_frames() -> None:
    subscriptions: list[dict[str, Any]] = []

    async def handler(ws: ServerConnection) -> None:
        subscriptions.append(json.loads(await asyncio.wait_for(ws.recv(), 3)))
        confirmation = {"MessageType": "SubscriptionConfirmation", "Message": {}}
        await ws.send(
            json.dumps(confirmation).encode()
        )  # bytes => binary frame, like the real service
        await ws.send(json.dumps(POSITION).encode())
        await ws.wait_closed()

    stop = asyncio.Event()
    async with fake_server(handler) as url:
        client = make_client(url, stop)
        messages = client.messages()
        message = await asyncio.wait_for(anext(messages), 3)
        stop.set()
        await messages.aclose()

    assert message.mmsi == 259000420
    assert subscriptions == [
        {
            "APIKey": "test-key",
            "BoundingBoxes": [[[-23.85, -46.45], [-24.10, -46.20]]],
            "FilterMessageTypes": ["PositionReport", "ShipStaticData"],
        }
    ]


async def test_client_skips_junk_and_unwanted_frames() -> None:
    async def handler(ws: ServerConnection) -> None:
        await ws.recv()
        await ws.send(b"this is not json")
        await ws.send(json.dumps([1, 2, 3]))
        await ws.send(json.dumps({"MessageType": "AidsToNavigationReport", "Message": {}}))
        await ws.send(json.dumps(POSITION).encode())
        await ws.wait_closed()

    stop = asyncio.Event()
    async with fake_server(handler) as url:
        client = make_client(url, stop)
        messages = client.messages()
        message = await asyncio.wait_for(anext(messages), 3)
        stop.set()
        await messages.aclose()

    assert message.msg_type == "PositionReport"
    assert client.bad_frames == 2
    assert client.ignored == 1


async def test_client_reconnects_after_a_drop_and_resubscribes() -> None:
    connections: list[dict[str, Any]] = []

    async def handler(ws: ServerConnection) -> None:
        connections.append(json.loads(await ws.recv()))
        frame = json.loads(json.dumps(POSITION))
        frame["Message"]["PositionReport"]["UserID"] = 200000000 + len(connections)
        await ws.send(json.dumps(frame).encode())
        if len(connections) == 1:
            await ws.close()  # the server drops us after the first message
        else:
            await ws.wait_closed()

    stop, sleeps = asyncio.Event(), []
    async with fake_server(handler) as url:
        client = make_client(url, stop, sleeps)
        messages = client.messages()
        first = await asyncio.wait_for(anext(messages), 3)
        second = await asyncio.wait_for(anext(messages), 3)
        stop.set()
        await messages.aclose()

    assert (first.mmsi, second.mmsi) == (200000001, 200000002)
    assert len(connections) == 2 and connections[0] == connections[1]  # subscribed again
    assert client.connections == 2
    # The first connection delivered data, so the backoff starts over: ~1 s, not more.
    assert len(sleeps) >= 1 and 0.5 <= sleeps[0] <= 1.0


async def test_backoff_keeps_growing_while_connections_deliver_nothing() -> None:
    async def handler(ws: ServerConnection) -> None:
        await ws.recv()
        await ws.close()  # accepts the subscription, then hangs up without sending data

    stop, sleeps = asyncio.Event(), []
    async with fake_server(handler) as url:
        client = make_client(url, stop, sleeps, stop_after=5)
        async for _ in client.messages():
            pytest.fail("no message was expected")

    assert len(sleeps) == 5
    for delay, ceiling in zip(sleeps, [1, 2, 4, 8, 16], strict=True):
        assert ceiling / 2 <= delay <= ceiling


async def test_error_frame_triggers_a_reconnect() -> None:
    attempts = 0

    async def handler(ws: ServerConnection) -> None:
        nonlocal attempts
        attempts += 1
        await ws.recv()
        await ws.send(json.dumps({"error": "Api Key Is Not Valid"}).encode())
        await ws.wait_closed()

    stop, sleeps = asyncio.Event(), []
    async with fake_server(handler) as url:
        client = make_client(url, stop, sleeps, stop_after=2)
        async for _ in client.messages():
            pytest.fail("no message was expected")

    assert attempts >= 2 and len(sleeps) == 2


async def test_unreachable_server_is_retried_with_backoff() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]  # nothing listens here once the socket closes

    stop, sleeps = asyncio.Event(), []
    client = make_client(f"ws://127.0.0.1:{port}", stop, sleeps, stop_after=3)
    async for _ in client.messages():
        pytest.fail("no message was expected")

    assert len(sleeps) == 3
    assert client.connections == 0


async def test_setting_stop_closes_the_connection_promptly() -> None:
    async def handler(ws: ServerConnection) -> None:
        await ws.recv()
        await ws.wait_closed()  # a quiet feed: never sends anything

    stop = asyncio.Event()
    async with fake_server(handler) as url:
        client = make_client(url, stop)

        async def drain() -> None:
            async for _ in client.messages():
                pass

        task = asyncio.create_task(drain())
        await asyncio.sleep(0.2)
        stop.set()
        await asyncio.wait_for(task, timeout=2)


async def test_setting_stop_interrupts_a_handshake_that_never_completes() -> None:
    async def silent(_reader: asyncio.StreamReader, _writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(30)  # accepts the TCP connection, never answers the handshake

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    stop = asyncio.Event()
    client = AisStreamClient(
        api_key=SecretStr("k"), bbox=BBOX, stop=stop, url=f"ws://127.0.0.1:{port}", open_timeout=60
    )

    async def drain() -> None:
        async for _ in client.messages():
            pass

    task = asyncio.create_task(drain())
    await asyncio.sleep(0.3)
    stop.set()
    try:
        await asyncio.wait_for(task, timeout=2)  # far below the 60 s handshake timeout
    finally:
        server.close()
