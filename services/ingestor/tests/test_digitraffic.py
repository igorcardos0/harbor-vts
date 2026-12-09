import asyncio
import json
import random
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import aiomqtt
import pytest

from harbor_common.contracts import validate_event
from harbor_ingestor.digitraffic import (
    DigitrafficClient,
    decode_eta,
    in_bbox,
    parse_location,
    parse_metadata,
)
from harbor_ingestor.pipeline import to_envelope

HELSINKI = (59.6, 23.0, 60.6, 28.0)

# Real messages captured from wss://meri.digitraffic.fi/mqtt on 2026-12-09.
LOCATION_TURKU = {  # outside the Helsinki box (Gulf of Bothnia side)
    "cog": 155.4,
    "heading": 58,
    "lat": 60.43932,
    "lon": 21.396802,
    "navStat": 0,
    "posAcc": False,
    "raim": False,
    "rot": 0,
    "sog": 0.0,
    "time": 1796821489,
}
LOCATION_HELSINKI = {**LOCATION_TURKU, "lat": 60.15, "lon": 24.95, "sog": 10.7, "cog": 326.6}
METADATA_PILOT = {
    "callSign": "OJ2971",
    "destination": "",
    "draught": 25,
    "eta": 1596,
    "imo": 0,
    "name": "PILOT L228",
    "posType": 0,
    "refA": 12,
    "refB": 3,
    "refC": 2,
    "refD": 3,
    "timestamp": 1796821489711,
    "type": 50,
}
METADATA_COASTER = {
    "callSign": "PCNK",
    "destination": "EE VEB",
    "draught": 39,
    "eta": 783744,
    "imo": 9518268,
    "name": "GAASTBORG ",
    "posType": 1,
    "refA": 89,
    "refB": 11,
    "refC": 8,
    "refD": 7,
    "timestamp": 1796821489757,
    "type": 70,
}


# -- mapping -------------------------------------------------------------------------------


def test_location_becomes_an_aisstream_position_report() -> None:
    message = parse_location(230939360, LOCATION_TURKU)
    assert message is not None
    assert (message.mmsi, message.msg_type) == (230939360, "PositionReport")
    assert (message.lat, message.lon) == (60.43932, 21.396802)
    assert message.occurred_at == datetime.fromtimestamp(1796821489, UTC)

    report = message.raw["Message"]["PositionReport"]
    assert message.raw["MessageType"] == "PositionReport"
    assert report["UserID"] == 230939360
    assert report["Latitude"] == 60.43932 and report["Longitude"] == 21.396802
    assert (report["Cog"], report["Sog"], report["TrueHeading"]) == (155.4, 0.0, 58)
    assert report["NavigationalStatus"] == 0
    assert report["Timestamp"] == message.occurred_at.second


def test_not_available_values_pass_through_untouched() -> None:
    # The live feed does send sog 102.3 (AIS "not available"); the processor decides what to do.
    message = parse_location(1, {**LOCATION_TURKU, "sog": 102.3, "heading": 511})
    assert message is not None
    report = message.raw["Message"]["PositionReport"]
    assert (report["Sog"], report["TrueHeading"]) == (102.3, 511)


def test_metadata_becomes_ship_static_data_with_converted_units() -> None:
    message = parse_metadata(246845000, METADATA_COASTER)
    assert message is not None
    assert (message.msg_type, message.lat, message.lon) == ("ShipStaticData", None, None)

    data = message.raw["Message"]["ShipStaticData"]
    assert data["Name"] == "GAASTBORG"  # trailing space stripped
    assert data["MaximumStaticDraught"] == 3.9  # the feed sends 1/10 m
    assert data["Dimension"] == {"A": 89, "B": 11, "C": 8, "D": 7}
    assert (data["ImoNumber"], data["Type"], data["Destination"]) == (9518268, 70, "EE VEB")
    assert data["Eta"] == {"Month": 11, "Day": 30, "Hour": 22, "Minute": 0}
    assert message.occurred_at == datetime.fromtimestamp(1796821489.757, UTC)


@pytest.mark.parametrize(
    ("packed", "expected"),
    [
        (783744, (11, 30, 22, 0)),  # GAASTBORG, real
        (801152, (12, 7, 6, 0)),  # EVA DIAMOND, real
        (778688, (11, 28, 7, 0)),  # BALTIC SUMMER, real
        (1596, (0, 0, 24, 60)),  # PILOT L228: the AIS "not available" ETA
        (None, (0, 0, 0, 0)),
    ],
)
def test_eta_is_decoded_from_its_bit_packed_form(packed: object, expected: tuple[int, ...]) -> None:
    eta = decode_eta(packed)
    assert (eta["Month"], eta["Day"], eta["Hour"], eta["Minute"]) == expected


def test_converted_messages_are_valid_digitraffic_events() -> None:
    for message in (
        parse_location(230939360, LOCATION_TURKU),
        parse_metadata(246845000, METADATA_COASTER),
        parse_metadata(230986740, METADATA_PILOT),
    ):
        assert message is not None
        envelope = to_envelope(message, "digitraffic")
        assert envelope.source == "digitraffic"
        validate_event(envelope.to_dict())


def test_the_same_location_has_the_same_event_id() -> None:
    first, second = parse_location(1, LOCATION_TURKU), parse_location(1, LOCATION_TURKU)
    assert first is not None and second is not None
    assert to_envelope(first, "digitraffic").event_id == to_envelope(second, "digitraffic").event_id


@pytest.mark.parametrize("body", [{}, {"lat": 1.0, "lon": 2.0}, {**LOCATION_TURKU, "lat": "x"}])
def test_incomplete_locations_are_dropped(body: dict[str, Any]) -> None:
    assert parse_location(1, body) is None


def test_metadata_without_timestamp_is_dropped() -> None:
    assert parse_metadata(1, {"name": "X"}) is None


def test_bbox_check() -> None:
    assert in_bbox(60.15, 24.95, HELSINKI)
    assert not in_bbox(60.43932, 21.396802, HELSINKI)
    assert not in_bbox(-23.98, -46.3, HELSINKI)


# -- client, with a fake MQTT library boundary --------------------------------------------


@dataclass
class Msg:
    topic: str
    payload: bytes


def loc(mmsi: int, body: dict[str, Any]) -> Msg:
    return Msg(f"vessels-v2/{mmsi}/location", json.dumps(body).encode())


def meta(mmsi: int, body: dict[str, Any]) -> Msg:
    return Msg(f"vessels-v2/{mmsi}/metadata", json.dumps(body).encode())


HANG = object()  # the connection stays open and quiet


class FakeClient:
    def __init__(self, script: list[Any]) -> None:
        self._script = script
        self.subscribed: list[str] = []

    async def subscribe(self, topic: str) -> None:
        self.subscribed.append(topic)

    @property
    def messages(self) -> AsyncIterator[Msg]:
        return self._generate()

    async def _generate(self) -> AsyncIterator[Msg]:
        for item in self._script:
            if isinstance(item, Exception):
                raise item
            if item is HANG:
                await asyncio.Event().wait()
            yield item


def scripted(
    sessions: list[Any],
) -> tuple[Callable[[], AbstractAsyncContextManager[Any]], list[FakeClient]]:
    """Each session is a list of messages/exceptions/HANG, or an exception raised on connect."""
    remaining = iter(sessions)
    clients: list[FakeClient] = []

    @asynccontextmanager
    async def connect() -> AsyncIterator[FakeClient]:
        script = next(remaining, [HANG])
        if isinstance(script, Exception):
            raise script
        client = FakeClient(script)
        clients.append(client)
        yield client

    return connect, clients


def make_client(
    sessions: list[Any],
    stop: asyncio.Event,
    sleeps: list[float] | None = None,
    stop_after: int = 99,
    silence_timeout: float = 5.0,
) -> tuple[DigitrafficClient, list[FakeClient]]:
    recorded = sleeps if sleeps is not None else []
    connect, clients = scripted(sessions)

    async def fake_sleep(delay: float) -> None:
        recorded.append(delay)
        if len(recorded) >= stop_after:
            stop.set()

    client = DigitrafficClient(
        bbox=HELSINKI,
        stop=stop,
        connect=connect,
        rng=random.Random(3),
        sleep=fake_sleep,
        silence_timeout=silence_timeout,
    )
    return client, clients


async def collect(client: DigitrafficClient, stop: asyncio.Event, count: int) -> list[Any]:
    out: list[Any] = []
    messages = client.messages()
    try:
        async for message in messages:
            out.append(message)
            if len(out) >= count:
                break
    finally:
        stop.set()
        await messages.aclose()
    return out


async def test_subscribes_to_locations_metadata_and_status() -> None:
    stop = asyncio.Event()
    client, clients = make_client([[loc(1, LOCATION_HELSINKI), HANG]], stop)
    await asyncio.wait_for(collect(client, stop, 1), 3)
    assert clients[0].subscribed == [
        "vessels-v2/+/location",
        "vessels-v2/+/metadata",
        "vessels-v2/status",
    ]


async def test_only_vessels_inside_the_area_are_forwarded() -> None:
    stop = asyncio.Event()
    script = [
        loc(230939360, LOCATION_TURKU),  # outside
        Msg("vessels-v2/status", b'{"updated": 1796821495}'),  # not a vessel topic
        loc(230939361, LOCATION_HELSINKI),  # inside
        HANG,
    ]
    client, _ = make_client([script], stop)
    (message,) = await asyncio.wait_for(collect(client, stop, 1), 3)

    assert message.mmsi == 230939361
    assert client.outside_area == 1


async def test_metadata_is_forwarded_only_for_vessels_already_seen_in_the_area() -> None:
    stop = asyncio.Event()
    script = [
        meta(111111111, METADATA_COASTER),  # never seen in the area: dropped
        loc(246845000, LOCATION_HELSINKI),
        meta(246845000, METADATA_COASTER),  # seen: forwarded
        loc(230939360, LOCATION_TURKU),
        meta(230939360, METADATA_PILOT),  # seen only outside the area: dropped
        HANG,
    ]
    client, _ = make_client([script], stop)
    messages = await asyncio.wait_for(collect(client, stop, 2), 3)

    assert [(m.mmsi, m.msg_type) for m in messages] == [
        (246845000, "PositionReport"),
        (246845000, "ShipStaticData"),
    ]


async def test_garbage_is_counted_and_skipped() -> None:
    stop = asyncio.Event()
    script = [
        Msg("vessels-v2/123/location", b"not json"),
        Msg("vessels-v2/notanumber/location", b"{}"),
        Msg("vessels-v2/123/location", b"[1, 2]"),
        Msg("vessels-v2/123/location", b'{"lat": 60.1}'),
        loc(5, LOCATION_HELSINKI),
        HANG,
    ]
    client, _ = make_client([script], stop)
    (message,) = await asyncio.wait_for(collect(client, stop, 1), 3)

    assert message.mmsi == 5
    assert client.bad_messages == 4


async def test_reconnects_after_a_dropped_connection_and_resubscribes() -> None:
    stop, sleeps = asyncio.Event(), []
    sessions = [
        [loc(1, LOCATION_HELSINKI), aiomqtt.MqttError("connection lost")],
        [loc(2, LOCATION_HELSINKI), HANG],
    ]
    client, clients = make_client(sessions, stop, sleeps)
    messages = await asyncio.wait_for(collect(client, stop, 2), 3)

    assert [m.mmsi for m in messages] == [1, 2]
    assert len(clients) == 2 and clients[0].subscribed == clients[1].subscribed
    assert client.connections == 2
    # The first connection delivered data, so the backoff restarted: ~5 s, not more.
    assert len(sleeps) == 1 and 2.5 <= sleeps[0] <= 5.0


async def test_backoff_grows_when_connections_keep_failing() -> None:
    stop, sleeps = asyncio.Event(), []
    sessions = [OSError("unreachable")] * 4
    client, _ = make_client(sessions, stop, sleeps, stop_after=4)
    async for _ in client.messages():
        pytest.fail("no message was expected")

    for delay, ceiling in zip(sleeps, [5, 10, 20, 40], strict=True):
        assert ceiling / 2 <= delay <= ceiling


async def test_a_silent_connection_is_dropped_and_retried() -> None:
    stop, sleeps = asyncio.Event(), []
    client, clients = make_client(
        [[HANG], [HANG]], stop, sleeps, stop_after=1, silence_timeout=0.05
    )
    async for _ in client.messages():
        pytest.fail("no message was expected")

    assert len(sleeps) == 1 and len(clients) == 1


async def test_setting_stop_ends_a_quiet_connection_promptly() -> None:
    stop = asyncio.Event()
    client, _ = make_client([[HANG]], stop)

    async def drain() -> None:
        async for _ in client.messages():
            pass

    task = asyncio.create_task(drain())
    await asyncio.sleep(0.2)
    stop.set()
    await asyncio.wait_for(task, timeout=2)
