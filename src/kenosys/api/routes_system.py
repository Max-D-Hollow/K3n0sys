"""Health, version, SSE, settings and the desktop link."""

from __future__ import annotations

import asyncio
import socket
import sys
import tomllib
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from .. import __version__
from ..config import Config
from ..db import health as db_health
from ..events import bus, sse
from ..network import netns_status

router = APIRouter(tags=["system"])


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def desktop_info(config: Config) -> dict[str, Any]:
    host = config.host
    port = 6080
    path = "/vnc.html?autoconnect=1&resize=scale&reconnect=1"
    return {
        "label": "Escritorio noVNC",
        "host": host,
        "port": port,
        "open": _port_open(host, port) if host else False,
        "url": f"http://{host}:{port}{path}" if host else None,
        "note": "Servicio noVNC existente; Kenosys no lo reconstruye.",
    }


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@router.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, Any]:
    return {"ok": True, "app": "kenosys", "version": __version__}


@router.get("/api/version")
async def version(request: Request) -> dict[str, Any]:
    config: Config = request.app.state.config
    opencode = request.app.state.opencode
    try:
        oc = await asyncio.wait_for(opencode.health(), timeout=8)
    except Exception as exc:  # pragma: no cover - defensive
        oc = {"ok": False, "detail": str(exc)}
    tor = await request.app.state.tor.status()
    tor_data = tor.as_dict()
    tor_data["socks_port"] = request.app.state.tor.socks_port
    proxy = request.app.state.proxy.status()
    return {
        "app": "Kenosys",
        "version": __version__,
        "python": sys.version.split()[0],
        "host": config.host,
        "port": config.port,
        "url": config.url,
        "database": db_health(),
        "tor": tor_data,
        "netns": netns_status(config),
        "opencode": oc,
        "proxy": {**proxy, "ca_url": "/ca"},
        "desktop": desktop_info(config),
        "token_required": True,
    }


@router.get("/api/events")
async def events(request: Request) -> StreamingResponse:
    async def stream():
        queue = await bus.subscribe()
        try:
            yield "retry: 2500\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield sse(event)
        finally:
            await bus.unsubscribe(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/api/settings")
def get_settings(request: Request) -> dict[str, Any]:
    config: Config = request.app.state.config
    return {
        "path": str(config.path),
        "toml": config.as_toml(),
        "load_error": config.load_error,
        "explicit_path": config.path.exists(),
    }


@router.put("/api/settings")
def put_settings(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    config: Config = request.app.state.config
    text = str(payload.get("toml") or "")
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"TOML inválido: {exc}") from exc
    return _save(request, config, parsed)


@router.patch("/api/settings")
def patch_settings(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    config: Config = request.app.state.config
    updates = payload.get("updates")
    if not isinstance(updates, dict) or not updates:
        raise HTTPException(status_code=400, detail="updates debe ser un objeto no vacío")
    return _save(request, config, _merge(config.values, updates))


def _save(request: Request, config: Config, values: dict[str, Any]) -> dict[str, Any]:
    old_host, old_port = config.host, config.port
    old_db = config.database_url
    try:
        config.save(values)
        config.reload()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo guardar: {exc}") from exc
    policy = request.app.state.host_policy
    if policy is not None:
        policy.refresh()
    restart = (config.host, config.port) != (old_host, old_port) or config.database_url != old_db
    return {
        "ok": True,
        "toml": config.as_toml(),
        "restart_required": restart,
        "detail": "Reinicia con `kenosys off && kenosys on` para aplicar host, puerto o base de datos."
        if restart
        else "Aplicado en caliente donde el componente lo permite.",
    }


@router.get("/api/config/raw")
def raw_config(request: Request) -> dict[str, Any]:
    config: Config = request.app.state.config
    return {"path": str(config.path), "toml": config.as_toml(), "load_error": config.load_error}
