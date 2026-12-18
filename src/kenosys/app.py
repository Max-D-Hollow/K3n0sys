"""FastAPI application factory and process lifecycle.

The CLI starts Uvicorn against ``kenosys.app:app``. The factory is also used by
tests, which is why nothing here reads the command line.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import (
    routes_cases,
    routes_console,
    routes_entities,
    routes_geo,
    routes_intercept,
    routes_runs,
    routes_system,
)
from .auth import AuthMiddleware, HostPolicy, new_token
from .config import Config, load_config
from .db import get_session_factory, init_db
from .events import bus
from .intercept.intruder import IntruderManager
from .intercept.proxy import ProxyManager
from .network import TorManager
from .opencode_bridge import OpencodeClient
from .runner.engine import Runner

log = logging.getLogger("kenosys.app")

ROOT = Path(__file__).resolve().parents[2]
WEB_DIST = Path(os.environ.get("KENOSYS_WEB_DIST", ROOT / "web" / "dist"))


def _missing_frontend() -> HTMLResponse:
    return HTMLResponse(
        """<!doctype html><html lang="es"><meta charset="utf-8">
        <title>Kenosys</title>
        <style>
          body{margin:0;min-height:100vh;display:grid;place-items:center;background:#07090a;
          color:#e6e9e4;font:15px/1.6 ui-sans-serif,system-ui,sans-serif}
          main{max-width:560px;padding:40px}
          h1{font-size:20px;letter-spacing:.14em;text-transform:uppercase;margin:0 0 12px}
          code{color:#a3b23f}
          p{color:#8b9691}
        </style>
        <main><h1>Kenosys</h1>
        <p>La API está activa, pero el frontend no está compilado.</p>
        <p>Ejecuta <code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code>,
        o vuelve a lanzar <code>kenosys on</code>: el CLI lo compila si falta.</p>
        <p>Salud: <code>/healthz</code> · API: <code>/docs</code></p></main></html>"""
    )


def create_app(config: Config | None = None, token: str | None = None) -> FastAPI:
    config = config or load_config()
    config.ensure_dirs()

    resolved_token = token or os.environ.get("KENOSYS_TOKEN") or config.token()
    if not resolved_token:
        resolved_token = new_token()
        config.write_runtime(token=resolved_token)

    policy = HostPolicy(config.allowed_hosts, config.allowed_suffixes)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Any:
        log.info("Iniciando Kenosys en %s:%s", config.host, config.port)
        init_db(config)
        app.state.session_factory = get_session_factory()
        app.state.tor = TorManager(config)
        app.state.proxy = ProxyManager(config)
        app.state.runner = Runner(config, app.state.tor, bus)
        app.state.intruder = IntruderManager(config, app.state.tor, bus)
        app.state.opencode = OpencodeClient(config)
        app.state.started_at = asyncio.get_running_loop().time()

        tor_task: asyncio.Task[Any] | None = None
        if str(config.get("network.tor", "strict")) == "strict" and bool(
            config.get("network.autostart", True)
        ):
            tor_task = asyncio.create_task(app.state.tor.start(), name="kenosys-tor")
        app.state.tor_task = tor_task
        try:
            yield
        finally:
            log.info("Cerrando Kenosys")
            for task in list(getattr(app.state, "intruder").tasks.values()):
                task.cancel()
            await app.state.proxy.stop()
            if tor_task and not tor_task.done():
                tor_task.cancel()
                try:
                    await tor_task
                except (asyncio.CancelledError, Exception):
                    pass
            await app.state.tor.stop()

    developer = bool(config.get("app.developer", False))
    app = FastAPI(
        title="Kenosys",
        version=__version__,
        description="Banco de trabajo local para ciberseguridad ofensiva y de investigación.",
        lifespan=lifespan,
        docs_url="/docs" if developer else None,
        redoc_url=None,
        openapi_url="/openapi.json" if developer else None,
    )

    app.state.config = config
    app.state.token = resolved_token
    app.state.host_policy = policy

    app.add_middleware(
        AuthMiddleware,
        token_provider=lambda: app.state.token,
        policy=policy,
        max_body_bytes=lambda: int(app.state.config.get("app.max_request_bytes", 4 * 1024 * 1024)),
    )

    app.include_router(routes_system.router)
    app.include_router(routes_cases.router)
    app.include_router(routes_entities.router)
    app.include_router(routes_console.router)
    app.include_router(routes_runs.router)
    app.include_router(routes_geo.router)
    app.include_router(routes_intercept.router)

    assets_dir = WEB_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/", include_in_schema=False)
    def index() -> Any:
        target = WEB_DIST / "index.html"
        if target.is_file():
            return FileResponse(target, media_type="text/html; charset=utf-8")
        return _missing_frontend()

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> Any:
        if full_path.startswith(("api/", "healthz", "ca", "docs", "openapi.json")):
            raise HTTPException(status_code=404, detail="No encontrado")
        candidate = (WEB_DIST / full_path).resolve()
        try:
            candidate.relative_to(WEB_DIST.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="No encontrado") from None
        if candidate.is_file():
            return FileResponse(candidate)
        target = WEB_DIST / "index.html"
        if target.is_file():
            return FileResponse(target, media_type="text/html; charset=utf-8")
        return _missing_frontend()

    return app


app = create_app()


def main() -> None:  # pragma: no cover - convenience for `python -m kenosys.app`
    import uvicorn

    config = load_config()
    uvicorn.run(app, host=config.host, port=config.port, log_level="info", access_log=False)


if __name__ == "__main__":  # pragma: no cover
    main()
