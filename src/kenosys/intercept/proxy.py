"""Lifecycle for the embedded mitmproxy recorder."""

from __future__ import annotations

import asyncio
import os
import secrets
import shutil
from pathlib import Path
from typing import Any

from ..config import Config, resolve_program

ADDON_PATH = Path(__file__).with_name("addon.py")


class ProxyManager:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.process: asyncio.subprocess.Process | None = None
        self.case_id: str | None = None
        self.mode: str | None = None
        self.auth: str | None = None
        self.port: int = int(config.get("interceptor.port", 8080))
        self.host: str = self._listen_host()

    def _listen_host(self) -> str:
        configured = str(self.config.get("interceptor.listen_host", "auto"))
        if configured != "auto":
            return configured
        return self.config.host

    @property
    def confdir(self) -> Path:
        return self.config.data_dir / "mitmproxy"

    @property
    def ca_path(self) -> Path:
        return self.confdir / "mitmproxy-ca-cert.pem"

    @property
    def available(self) -> bool:
        return bool(resolve_program("mitmdump")) and ADDON_PATH.exists()

    def status(self) -> dict[str, Any]:
        running = self.process is not None and self.process.returncode is None
        return {
            "available": self.available,
            "running": running,
            "host": self.host,
            "port": self.port,
            "mode": self.mode,
            "case_id": self.case_id,
            "auth": self.auth if running else None,
            "ca": self.ca_path.exists(),
            "ca_fingerprint": self._ca_fingerprint(),
            "detail": "capturando" if running else ("listo" if self.available else "mitmproxy no instalado"),
        }

    def _ca_fingerprint(self) -> str | None:
        if not self.ca_path.exists():
            return None
        import hashlib

        return hashlib.sha256(self.ca_path.read_bytes()).hexdigest()

    async def start(self, case_id: str, mode: str, case_scope: bool = True) -> dict[str, Any]:
        if not self.available:
            raise RuntimeError("mitmproxy no está instalado (falta mitmdump)")
        if self.process and self.process.returncode is None:
            await self.stop()
        self.confdir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.confdir, 0o700)
        self.case_id = case_id
        self.mode = mode
        self.auth = str(self.config.get("interceptor.proxyauth", "") or "")
        if not self.auth and self.host not in {"127.0.0.1", "localhost"}:
            self.auth = f"kenosys:{secrets.token_urlsafe(10)}"
        args = [
            resolve_program("mitmdump") or "mitmdump",
            "-q",
            "-s",
            str(ADDON_PATH),
            "--listen-host",
            self.host,
            "--listen-port",
            str(self.port),
            "--set",
            f"confdir={self.confdir}",
            "--set",
            "block_global=false",
        ]
        if self.auth:
            args.extend(["--set", f"proxyauth={self.auth}"])
        if mode == "upstream":
            upstream = str(self.config.get("interceptor.upstream", "socks5://127.0.0.1:9050"))
            args.extend(["--mode", f"upstream:{upstream}"])
        else:
            args.extend(["--mode", "regular"])
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", str(self.config.data_dir)),
            "KENOSYS_API": f"http://127.0.0.1:{self.config.port}",
            "KENOSYS_TOKEN": self.config.token(),
            "KENOSYS_CASE_ID": case_id,
            "KENOSYS_MAX_BODY": str(self.config.get("interceptor.max_body_bytes", 1024 * 1024)),
        }
        self.process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        await asyncio.sleep(1.2)
        if self.process.returncode is not None:
            detail = "mitmdump terminó al arrancar"
            self.process = None
            raise RuntimeError(detail)
        return self.status()

    async def stop(self) -> None:
        proc = self.process
        self.process = None
        self.case_id = None
        self.mode = None
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=6)
            except (ProcessLookupError, TimeoutError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
