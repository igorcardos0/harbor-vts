"""The FastAPI application."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_api import __version__
from harbor_api.db import make_engine
from harbor_api.errors import install_error_handlers
from harbor_api.kafka_feed import run_feed_forever
from harbor_api.live import LiveHub
from harbor_api.ratelimit import RateLimiter
from harbor_api.routes import alerts, auth, health, stats, vessels, ws, zones
from harbor_common.log import bind_correlation_id, get_logger
from harbor_common.settings import Settings

log = get_logger("harbor_api")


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
