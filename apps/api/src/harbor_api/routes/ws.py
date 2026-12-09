from __future__ import annotations

import asyncio
import contextlib
import json

import jwt
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from harbor_api.limits import validate_bbox
from harbor_api.live import Client
from harbor_api.security import decode_token

router = APIRouter()

WS_UNAUTHORIZED = 4401


async def _sender(ws: WebSocket, client: Client) -> None:
    """Writes to ONE client. If its connection is slow, only this task waits."""
    while True:
        await client.event.wait()
        alerts = client.take_alerts()  # no await between the two takes: nothing is lost
        frame, statics = client.take()
        for alert in alerts:
            await ws.send_json({"type": "alert", "alert": alert})
        if statics:
            await ws.send_json({"type": "static", "items": statics})
        if frame is not None:
            await ws.send_json(frame)


@router.websocket("/ws/live")
async def live(ws: WebSocket, token: str = Query(default="")) -> None:
    """Browsers cannot set headers on a WebSocket, so the token travels in the query string."""
    secret = ws.app.state.settings.jwt_secret.get_secret_value()
    try:
        decode_token(token, secret)
    except jwt.PyJWTError:
        await ws.close(code=WS_UNAUTHORIZED)
        return

    await ws.accept()
    hub = ws.app.state.hub
    client = Client()
    hub.register(client)
    sender = asyncio.create_task(_sender(ws, client))
    try:
        while True:
            try:
                message = json.loads(await ws.receive_text())
                kind = message["type"]
            except (ValueError, KeyError, TypeError):
                await ws.send_json({"type": "error", "detail": "expected JSON with a 'type'"})
                continue
            if kind == "ping":
                await ws.send_json({"type": "pong"})
            elif kind == "subscribe":
                try:
                    box = tuple(float(v) for v in message["bbox"])
                    if len(box) != 4:
                        raise ValueError
                    client.bbox = validate_bbox((box[0], box[1], box[2], box[3]))
                except HTTPException as exc:
                    detail = (
                        exc.detail.get("detail") if isinstance(exc.detail, dict) else exc.detail
                    )
                    await ws.send_json({"type": "error", "detail": detail})
                except (ValueError, KeyError, TypeError):
                    await ws.send_json({"type": "error", "detail": "bbox needs 4 numbers"})
            else:
                await ws.send_json({"type": "error", "detail": f"unknown type {kind!r}"})
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sender
        hub.unregister(client)
