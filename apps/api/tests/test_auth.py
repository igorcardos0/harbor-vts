from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from api_support import TEST_SECRET, auth

from harbor_api.security import User, create_token, hash_password, verify_password

pytestmark = pytest.mark.integration


async def test_login_returns_a_token_the_api_accepts(
    client: httpx.AsyncClient, tokens: dict[str, str]
) -> None:
    response = await client.post(
        "/auth/login", json={"email": "operator@harbor.local", "password": "harbor-dev"}
    )
    body = response.json()
    assert response.status_code == 200
    assert body["token_type"] == "bearer" and body["expires_in"] == 8 * 3600
    assert body["user"] == {
        "id": body["user"]["id"], "email": "operator@harbor.local", "role": "operator",
    }  # fmt: skip

    me = await client.get("/me", headers=auth(body["access_token"]))
    assert me.status_code == 200 and me.json()["role"] == "operator"


async def test_the_email_is_not_case_sensitive(
    client: httpx.AsyncClient, tokens: dict[str, str]
) -> None:
    response = await client.post(
        "/auth/login", json={"email": " Viewer@Harbor.LOCAL ", "password": "harbor-dev"}
    )
    assert response.status_code == 200


async def test_wrong_password_and_unknown_user_look_identical(
    client: httpx.AsyncClient, tokens: dict[str, str]
) -> None:
    wrong = await client.post(
        "/auth/login", json={"email": "viewer@harbor.local", "password": "nope"}
    )
    unknown = await client.post(
        "/auth/login", json={"email": "ghost@harbor.local", "password": "nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.headers["content-type"] == "application/problem+json"
    # The e-mails of registered users cannot be discovered by comparing answers.
    strip = lambda r: {k: v for k, v in r.json().items() if k != "correlation_id"}  # noqa: E731
    assert strip(wrong) == strip(unknown)


async def test_login_validates_the_body_with_problem_json(client: httpx.AsyncClient) -> None:
    response = await client.post("/auth/login", json={"email": "a@b.c"})
    body = response.json()
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert body["title"] == "Validation error"
    assert body["errors"][0]["field"] == "body.password"


async def test_login_is_rate_limited_per_ip(client: httpx.AsyncClient) -> None:
    codes = []
    for _ in range(12):
        response = await client.post("/auth/login", json={"email": "x@y.z", "password": "wrong"})
        codes.append(response.status_code)
    assert codes[:10] == [401] * 10
    assert codes[10:] == [429, 429]
    assert int(response.headers["retry-after"]) > 0


async def test_protected_routes_need_a_token(client: httpx.AsyncClient) -> None:
    response = await client.get("/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["content-type"] == "application/problem+json"


HOUR = timedelta(hours=1)


def _expired(u: User) -> str:
    return create_token(u, TEST_SECRET, HOUR, now=datetime.now(UTC) - timedelta(hours=2))


def _wrong_secret(u: User) -> str:
    return create_token(u, "another-secret-another-secret-another", HOUR)


def _tampered(u: User) -> str:
    return create_token(u, TEST_SECRET, HOUR)[:-3] + "abc"


def _no_expiry(u: User) -> str:
    return jwt.encode({"sub": u.id, "role": "admin"}, TEST_SECRET, algorithm="HS256")


def _unknown_role(u: User) -> str:
    claims = {"sub": u.id, "role": "root", "exp": datetime.now(UTC) + HOUR}
    return jwt.encode(claims, TEST_SECRET, algorithm="HS256")


@pytest.mark.parametrize(
    "make_token",
    [_expired, _wrong_secret, _tampered, _no_expiry, _unknown_role, lambda u: "not.a.jwt"],
    ids=["expired", "wrong-secret", "tampered", "no-expiry", "unknown-role", "garbage"],
)
async def test_bad_tokens_are_rejected(
    client: httpx.AsyncClient, make_token: Callable[[User], str]
) -> None:
    token = make_token(User(id="1", email="a@b.c", role="viewer"))
    assert (await client.get("/me", headers=auth(token))).status_code == 401


async def test_an_unsigned_token_is_rejected(client: httpx.AsyncClient) -> None:
    # The classic "alg: none" attack must not work.
    forged = jwt.encode({"sub": "1", "role": "admin"}, key=None, algorithm="none")  # type: ignore[arg-type]
    assert (await client.get("/me", headers=auth(forged))).status_code == 401


@pytest.mark.parametrize(
    ("method", "path", "allowed"),
    [
        ("GET", "/vessels?bbox=-46.5,-24.2,-46.1,-23.8", {"viewer", "operator", "admin"}),
        ("GET", "/vessels/search?q=abc", {"viewer", "operator", "admin"}),
        ("GET", "/zones", {"viewer", "operator", "admin"}),
        ("GET", "/alerts", {"viewer", "operator", "admin"}),
        ("GET", "/stats", {"viewer", "operator", "admin"}),
        ("POST", "/alerts/00000000-0000-0000-0000-000000000000/ack", {"operator", "admin"}),
        ("POST", "/zones", {"admin"}),
        ("PUT", "/zones/00000000-0000-0000-0000-000000000000", {"admin"}),
        ("DELETE", "/zones/00000000-0000-0000-0000-000000000000", {"admin"}),
    ],
)
async def test_each_route_enforces_its_role(
    client: httpx.AsyncClient, tokens: dict[str, str], method: str, path: str, allowed: set[str]
) -> None:
    """The API, not the UI, decides: 401 without a token, 403 below the required role."""
    assert (await client.request(method, path)).status_code == 401
    for role, token in tokens.items():
        response = await client.request(method, path, headers=auth(token), json={})
        if role in allowed:
            assert response.status_code != 403, (role, response.text)
        else:
            assert response.status_code == 403, (role, response.text)
            assert response.json()["detail"].startswith("This action needs")


def test_password_hashing() -> None:
    hashed = hash_password("s3cret")
    assert hashed.startswith("$argon2") and "s3cret" not in hashed
    assert verify_password(hashed, "s3cret")
    assert not verify_password(hashed, "other")
    assert not verify_password(None, "anything")  # unknown user: always False, still costs a hash
    assert not verify_password("not-a-hash", "s3cret")
