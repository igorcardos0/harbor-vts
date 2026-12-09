"""The FastAPI application."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import Counter, Histogram
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_api import __version__
from harbor_api.db import make_engine
from harbor_api.errors import install_error_handlers
from harbor_api.kafka_feed import run_feed_forever
from harbor_api.live import LiveHub
from harbor_api.ratelimit import RateLimiter
from harbor_api.routes import alerts, auth, health, stats, vessels, ws, zones
from harbor_common.log import bind_correlation_id, get_logger
from harbor_common.metrics import register_counters, register_gauge
from harbor_common.settings import Settings

log = get_logger("harbor_api")

REQUESTS = Counter("harbor_api_requests_total", "HTTP requests", ["method", "route", "status"])
REQUEST_SECONDS = Histogram(
    "harbor_api_request_seconds",
    "HTTP request duration",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    hub: LiveHub | None = None,
    start_feed: bool = True,
) -> FastAPI:
    """`engine`, `hub` and `start_feed` exist so tests can plug fakes in or switch Kafka off."""
    settings = settings or Settings()
    engine = engine or make_engine(settings.database_url)
    hub = hub or LiveHub()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        tasks = [asyncio.create_task(hub.run_flusher(stop, settings.ws_flush_ms))]
        if start_feed:
            tasks.append(asyncio.create_task(run_feed_forever(settings.kafka_bootstrap, hub, stop)))
        if settings.jwt_secret.get_secret_value() == "change-me":
            log.warning("insecure_jwt_secret", hint="set JWT_SECRET before exposing this API")
        log.info("api_started", version=__version__)
        try:
            yield
        finally:
            stop.set()
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await engine.dispose()

    app = FastAPI(
        title="Harbor VTS API",
        version=__version__,
        description="Real-time maritime traffic monitoring. Roles: viewer < operator < admin.",
        lifespan=lifespan,
    )
    state: Any = app.state
    state.settings, state.engine, state.hub = settings, engine, hub
    state.login_limiter = RateLimiter(limit=10, window=60)
    state.guest_limiter = RateLimiter(limit=30, window=60)
    register_gauge("harbor_api_ws_clients", "Open WebSocket connections.", lambda: hub.clients)
    register_gauge(
        "harbor_api_feed_messages_per_second",
        "Position messages per second from Kafka.",
        lambda: hub.rate.per_second(),
    )
    register_counters(
        "harbor_api_ws_frames",
        "WebSocket frames replaced before a slow client read them.",
        lambda: {"dropped": hub.dropped_total},
        label="outcome",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID"],
    )

    @app.middleware("http")
    async def access_log(request: Request, call_next: Any) -> Response:
        # Each request runs in its own task, so the bound id never leaks into another request.
        correlation_id = bind_correlation_id(request.headers.get("x-correlation-id") or None)
        started = time.perf_counter()
        response: Response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        # The route *template* (/vessels/{mmsi}), never the real path: one series per MMSI would
        # grow without bound.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        elapsed = time.perf_counter() - started
        REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        REQUEST_SECONDS.labels(request.method, route).observe(elapsed)
        if request.url.path not in ("/health", "/ready"):
            log.info(
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                ms=round((time.perf_counter() - started) * 1000, 1),
            )
        return response

    install_error_handlers(app)
    for module in (health, auth, vessels, zones, alerts, stats, ws):
        app.include_router(module.router)
    return app
