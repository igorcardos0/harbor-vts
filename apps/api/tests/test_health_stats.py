import httpx
import pytest
from api_support import make_settings
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_api.app import create_app
from harbor_api.db import make_engine
from harbor_api.live import LiveHub

pytestmark = pytest.mark.integration


async def test_health_is_public_and_never_touches_the_database() -> None:
    dead = make_engine("postgresql+asyncpg://x:x@127.0.0.1:1/x")  # nothing listens there
    app = create_app(make_settings(), engine=dead, start_feed=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/health")).json() == {"status": "ok"}
        ready = await c.get("/ready")
        assert ready.status_code == 503
        assert ready.headers["content-type"] == "application/problem+json"
    await dead.dispose()


async def test_ready_when_the_database_is_reachable(client: httpx.AsyncClient) -> None:
    assert (await client.get("/ready")).json() == {"status": "ready"}


async def test_errors_are_problem_json_with_a_correlation_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/nope", headers={"X-Correlation-ID": "abc123"})
    body = response.json()
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-correlation-id"] == "abc123"
    assert (
        body["status"] == 404 and body["instance"] == "/nope" and body["correlation_id"] == "abc123"
    )


async def test_every_response_gets_a_correlation_id(client: httpx.AsyncClient) -> None:
    assert len((await client.get("/health")).headers["x-correlation-id"]) == 32


async def test_unexpected_errors_do_not_leak_details(engine: AsyncEngine) -> None:
    app = create_app(make_settings(), engine=engine, start_feed=False)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals: password=hunter2")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        response = await c.get("/boom")
    assert response.status_code == 500
    assert "hunter2" not in response.text and response.json()["title"] == "Internal server error"


async def test_stats_for_the_header(
    client: httpx.AsyncClient, viewer: dict[str, str], hub: LiveHub, data: object
) -> None:
    from api_support import Data

    assert isinstance(data, Data)
    await data.vessel(1)
    await data.vessel(2)
    await data.last(1, -23.98, -46.3)
    await data.last(2, -23.97, -46.3, ago_s=7200)  # not active
    for _ in range(50):
        hub.rate.add()
    body = (await client.get("/stats", headers=viewer)).json()
    assert body["active_vessels"] == 1
    assert body["open_alerts"] == 0
    assert body["msgs_per_s"] == pytest.approx(5.0)  # 50 messages over a 10 s window


async def test_cors_allows_the_dev_front_end(client: httpx.AsyncClient) -> None:
    response = await client.options(
        "/auth/login",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = await client.options(
        "/auth/login",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in other.headers


async def test_metrics_use_the_route_template_not_the_real_path() -> None:
    dead = make_engine("postgresql+asyncpg://x:x@127.0.0.1:1/x")
    hub = LiveHub()
    app = create_app(make_settings(), engine=dead, hub=hub, start_feed=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        await c.get("/vessels/710000123")  # 401, but the route still matches
        await c.get("/health")
        text = (await c.get("/metrics")).text
    assert 'route="/vessels/{mmsi}"' in text
    assert "710000123" not in text  # one series per MMSI would grow without bound
    assert "harbor_api_requests_total" in text
    assert "harbor_api_request_seconds_bucket" in text
    assert "harbor_api_ws_clients 0.0" in text
    await dead.dispose()
