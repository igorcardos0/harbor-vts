import httpx
from api_support import TEST_SECRET
from pydantic import SecretStr

from harbor_api.app import create_app
from harbor_api.db import make_engine
from harbor_api.live import LiveHub
from harbor_common.settings import Settings


def app_client(*, guest: bool) -> httpx.AsyncClient:
    settings = Settings(  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://x:x@127.0.0.1:1/x",
        jwt_secret=SecretStr(TEST_SECRET),
        guest_login=guest,
        _env_file=None,
    )
    engine = make_engine(settings.database_url)
    app = create_app(settings, engine=engine, hub=LiveHub(), start_feed=False)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_guest_login_is_off_by_default() -> None:
    async with app_client(guest=False) as client:
        assert (await client.post("/auth/guest")).status_code == 404


async def test_a_guest_is_a_read_only_viewer() -> None:
    async with app_client(guest=True) as client:
        response = await client.post("/auth/guest")
        assert response.status_code == 200
        body = response.json()
        assert body["user"]["role"] == "viewer"
        assert body["expires_in"] == 2 * 3600
        headers = {"Authorization": f"Bearer {body['access_token']}"}
        assert (await client.get("/me", headers=headers)).json()["role"] == "viewer"
        # A viewer cannot manage zones: the server refuses, whatever the UI shows.
        zone = {
            "type": "Feature",
            "properties": {"name": "x", "kind": "restricted"},
            "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
        }
        assert (await client.post("/zones", json=zone, headers=headers)).status_code == 403


async def test_guest_logins_are_rate_limited_per_address() -> None:
    async with app_client(guest=True) as client:
        codes = [(await client.post("/auth/guest")).status_code for _ in range(31)]
    assert codes[:30] == [200] * 30
    assert codes[30] == 429
