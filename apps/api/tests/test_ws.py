"""The /ws/live endpoint through Starlette's TestClient (the app runs on a background loop)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from api_support import TEST_SECRET, make_settings
from starlette.testclient import TestClient, WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from harbor_api.app import create_app
from harbor_api.live import LiveHub
from harbor_api.security import User, create_token

SANTOS = [-46.45, -24.10, -46.20, -23.85]


def token(role: str = "viewer") -> str:
    return create_token(User("1", "v@harbor.local", role), TEST_SECRET, timedelta(hours=1))


@pytest.fixture
def hub() -> LiveHub:
    return LiveHub()


@pytest.fixture
def http(hub: LiveHub) -> Iterator[TestClient]:
    # The WebSocket never touches the database (the token is stateless), so no engine is needed.
    app = create_app(make_settings(), hub=hub, start_feed=False)
    with TestClient(app) as client:
        yield client


def position(mmsi: int, t: int, lat: float = -23.98, lon: float = -46.30) -> dict[str, Any]:
    return {
        "mmsi": mmsi,
        "lat": lat,
        "lon": lon,
        "sog": 10.0,
        "cog": 90.0,
        "hdg": 90,
        "st": 0,
        "t": t,
    }


def feed(http: TestClient, hub: LiveHub, *items: dict[str, Any]) -> None:
    """Ingest from the thread of the app's event loop (the hub is not thread-safe)."""
    for item in items:
        http.portal.call(hub.ingest_position, item)  # type: ignore[union-attr]


def subscribe(ws: WebSocketTestSession, bbox: list[float] = SANTOS) -> None:
    ws.send_json({"type": "subscribe", "bbox": bbox})
    ws.send_json({"type": "ping"})
    assert ws.receive_json() == {"type": "pong"}  # the subscribe was processed before the pong


def test_a_connection_without_a_valid_token_is_refused(http: TestClient) -> None:
    for url in ("/ws/live", "/ws/live?token=garbage"):
        with pytest.raises(WebSocketDisconnect) as refused, http.websocket_connect(url):
            pass
        assert refused.value.code == 4401


def test_ping_pong(http: TestClient) -> None:
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_a_subscribed_client_receives_one_frame_with_the_vessels_in_its_area(
    http: TestClient, hub: LiveHub
) -> None:
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        subscribe(ws)
        feed(
            http, hub,
            position(1, 100), position(1, 101), position(1, 102),  # three messages, one vessel
            position(2, 100, lat=60.15, lon=24.95),  # outside the area
        )  # fmt: skip
        frame = ws.receive_json()
    assert frame["type"] == "positions"
    assert [(i["mmsi"], i["t"]) for i in frame["items"]] == [(1, 102)]
    assert set(frame["items"][0]) == {"mmsi", "lat", "lon", "sog", "cog", "hdg", "st", "t"}


def test_static_data_arrives_before_the_positions_of_a_new_vessel(
    http: TestClient, hub: LiveHub
) -> None:
    http.portal.call(  # type: ignore[union-attr]
        hub.ingest_static, {"mmsi": 1, "name": "MSC", "grp": "cargo", "len": 300.0}
    )
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        subscribe(ws)
        feed(http, hub, position(1, 100))
        first, second = ws.receive_json(), ws.receive_json()
    assert first == {
        "type": "static", "items": [{"mmsi": 1, "name": "MSC", "grp": "cargo", "len": 300.0}],
    }  # fmt: skip
    assert second["type"] == "positions"


def test_changing_the_subscription_changes_what_is_sent(http: TestClient, hub: LiveHub) -> None:
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        subscribe(ws, [23.0, 59.6, 28.0, 60.6])  # Helsinki
        feed(http, hub, position(1, 100))  # Santos: not for this client
        subscribe(ws)  # now Santos
        feed(http, hub, position(1, 101))
        frame = ws.receive_json()
    assert [i["t"] for i in frame["items"]] == [101]


@pytest.mark.parametrize(
    "message",
    [
        "not json",
        '{"no": "type"}',
        '{"type": "subscribe"}',
        '{"type": "subscribe", "bbox": [1, 2, 3]}',
        '{"type": "subscribe", "bbox": [10, 0, -10, 5]}',
        '{"type": "subscribe", "bbox": "abcd"}',
        '{"type": "dance"}',
    ],
)
def test_bad_messages_get_an_error_and_the_connection_stays_open(
    http: TestClient, message: str
) -> None:
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        ws.send_text(message)
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_disconnecting_unregisters_the_client(http: TestClient, hub: LiveHub) -> None:
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        ws.send_json({"type": "ping"})
        ws.receive_json()
        assert hub.clients == 1
    for _ in range(50):  # the server notices the close asynchronously
        if hub.clients == 0:
            break
        http.portal.call(lambda: None)  # type: ignore[union-attr]
    assert hub.clients == 0


def test_two_clients_are_independent(http: TestClient, hub: LiveHub) -> None:
    with (
        http.websocket_connect(f"/ws/live?token={token()}") as a,
        http.websocket_connect(f"/ws/live?token={token('operator')}") as b,
    ):
        subscribe(a)
        subscribe(b, [23.0, 59.6, 28.0, 60.6])
        feed(http, hub, position(1, 100), position(2, 100, lat=60.15, lon=24.95))
        assert [i["mmsi"] for i in a.receive_json()["items"]] == [1]
        assert [i["mmsi"] for i in b.receive_json()["items"]] == [2]


def test_alerts_are_pushed_to_clients_without_a_subscription(
    http: TestClient, hub: LiveHub
) -> None:
    with http.websocket_connect(f"/ws/live?token={token()}") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        alert = {
            "id": "a1",
            "type": "zone_entry",
            "severity": "high",
            "change": "opened",
            "mmsi": 7,
        }
        http.portal.call(hub.ingest_alert, alert)  # type: ignore[union-attr]
        assert ws.receive_json() == {"type": "alert", "alert": alert}
