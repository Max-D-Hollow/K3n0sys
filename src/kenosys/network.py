"""Tor lifecycle, egress policy and netns inspection.

There are two lanes, as in the plan:

* Lane A (CLI tools) needs a network namespace whose only exits are Tor's
  TransPort/DNSPort. Kenosys inspects it and fails closed; it does not silently
  run a tool outside it.
* Lane B (HTTP repeater/intruder/collectors) uses Tor's SOCKS5 port directly
  with remote DNS. This is the lane Kenosys can manage itself.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .config import Config, atomic_write, resolve_program
from .util import is_private_host

log = logging.getLogger("kenosys.network")


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def _binary(name: str) -> str | None:
    return shutil.which(name)


@dataclass
class TorStatus:
    available: bool
    managed: bool
    bootstrapped: bool
    socks: bool
    detail: str
    exit_ip: str | None = None
    started_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "managed": self.managed,
            "bootstrapped": self.bootstrapped,
            "socks": self.socks,
            "detail": self.detail,
            "exit_ip": self.exit_ip,
            "started_at": self.started_at,
        }


class TorManager:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.process: asyncio.subprocess.Process | None = None
        self.started_at: str | None = None
        self._started_by_us = False
        self._lock = asyncio.Lock()

    @property
    def torrc_path(self) -> Path:
        return self.config.data_dir / "tor" / "torrc"

    @property
    def log_path(self) -> Path:
        return self.config.data_dir / "tor" / "tor.log"

    @property
    def socks_port(self) -> int:
        return int(self.config.get("network.socks_port", 9050))

    @property
    def trans_port(self) -> int:
        return int(self.config.get("network.trans_port", 9040))

    @property
    def dns_port(self) -> int:
        return int(self.config.get("network.dns_port", 5353))

    @property
    def control_port(self) -> int:
        return int(self.config.get("network.control_port", 9051))

    def _write_torrc(self) -> None:
        data_dir = self.config.data_dir / "tor"
        data_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(data_dir, 0o700)
        lines = [
            f"SocksPort 127.0.0.1:{self.socks_port} IsolateDestAddr IsolateDestPort IsolateSOCKSAuth",
            f"TransPort 127.0.0.1:{self.trans_port} IsolateDestAddr IsolateDestPort",
            f"DNSPort 127.0.0.1:{self.dns_port}",
            f"ControlPort 127.0.0.1:{self.control_port}",
            "CookieAuthentication 1",
            f"DataDirectory {data_dir}",
            f"Log notice file {self.log_path}",
            "MaxCircuitDirtiness 60",
            "NewCircuitPeriod 30",
            "ClientUseIPv6 0",
            "ClientRejectInternalAddresses 1",
            "SafeLogging 1",
            "AutomapHostsOnResolve 1",
        ]
        bridges = self.config.get("network.bridges", []) or []
        if bridges:
            lines.append("UseBridges 1")
            lines.append("ClientTransportPlugin obfs4 exec /usr/bin/obfs4proxy")
            lines.extend(str(b) for b in bridges)
        atomic_write(self.torrc_path, "\n".join(lines) + "\n", mode=0o600)

    def _bootstrapped(self) -> bool:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return "Bootstrapped 100%" in text or "Bootstrapped 100% (done)" in text

    async def start(self) -> TorStatus:
        async with self._lock:
            if str(self.config.get("network.tor", "strict")) == "off":
                return await self.status()
            if str(self.config.get("network.manage_tor", True)).lower() in {"false", "0", "no"}:
                return await self.status()
            if _port_open("127.0.0.1", self.socks_port) and self._bootstrapped():
                return await self.status()
            if self.process and self.process.returncode is None:
                return await self.status()
            if not resolve_program("tor"):
                return TorStatus(False, False, False, False, "tor no está instalado")
            self._write_torrc()
            if self.log_path.exists():
                self.log_path.unlink()
            try:
                self.process = await asyncio.create_subprocess_exec(
                    resolve_program("tor") or "tor",
                    "-f",
                    str(self.torrc_path),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError as exc:
                return TorStatus(False, False, False, False, f"No se pudo arrancar tor: {exc}")
            self._started_by_us = True
            self.started_at = datetime.now(UTC).isoformat()
            for _ in range(90):
                await asyncio.sleep(1)
                if self.process.returncode is not None:
                    return TorStatus(
                        False, True, False, False, f"tor terminó: {self._log_tail()}"
                    )
                if self._bootstrapped() and _port_open("127.0.0.1", self.socks_port):
                    return await self.status()
            return TorStatus(
                False, True, False, _port_open("127.0.0.1", self.socks_port), f"tor no arrancó a tiempo: {self._log_tail()}"
            )

    def _log_tail(self, lines: int = 4) -> str:
        try:
            content = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ""
        return " | ".join(content[-lines:])

    async def stop(self) -> None:
        proc = self.process
        self.process = None
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=8)
            except (ProcessLookupError, TimeoutError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass

    async def status(self, check_exit: bool = False) -> TorStatus:
        installed = bool(resolve_program("tor"))
        socks = _port_open("127.0.0.1", self.socks_port)
        bootstrapped = self._bootstrapped()
        managed = self.process is not None and self.process.returncode is None
        detail = "listo" if socks and bootstrapped else "inactivo"
        if not installed:
            detail = "tor no instalado"
        elif socks and not bootstrapped:
            detail = "SOCKS activo, bootstrap sin confirmar"
        exit_ip = None
        if check_exit and socks:
            exit_ip = await self.exit_ip()
        return TorStatus(
            available=installed,
            managed=managed,
            bootstrapped=bootstrapped,
            socks=socks,
            detail=detail,
            exit_ip=exit_ip,
            started_at=self.started_at,
        )

    async def exit_ip(self) -> str | None:
        try:
            async with httpx.AsyncClient(
                proxy=f"socks5://127.0.0.1:{self.socks_port}",
                timeout=20,
                headers={"User-Agent": "Kenosys/0.1"},
            ) as client:
                response = await client.get("https://check.torproject.org/api/ip")
                data = response.json()
                return data.get("IP")
        except Exception:
            return None

    def proxy_url(self) -> str:
        return f"socks5://127.0.0.1:{self.socks_port}"

    def ready(self) -> bool:
        return _port_open("127.0.0.1", self.socks_port) and self._bootstrapped()


def netns_status(config: Config) -> dict[str, Any]:
    name = str(config.get("network.netns", "kns"))
    try:
        out = subprocess.run(
            ["ip", "netns", "list"], capture_output=True, text=True, timeout=3, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    exists = any(line.split()[0] == name for line in out.splitlines() if line.strip())
    tor_ready = _port_open("127.0.0.1", int(config.get("network.trans_port", 9040)))
    return {
        "name": name,
        "exists": exists,
        "tor_trans_port": tor_ready,
        "ready": bool(exists and tor_ready),
        "nft": bool(_binary("nft")),
        "ip": bool(_binary("ip")),
        "detail": "listo" if exists and tor_ready else ("namespace ausente" if not exists else "TransPort inactivo"),
    }


async def netns_leak_check(config: Config) -> dict[str, Any]:
    status = netns_status(config)
    if not status["exists"]:
        return {"ok": False, "detail": "El namespace no existe", **status}
    name = status["name"]
    checks: list[dict[str, Any]] = []

    async def run(argv: list[str], timeout: int = 30) -> dict[str, Any]:
        try:
            proc = await asyncio.create_subprocess_exec(
                "ip", "netns", "exec", name, *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return {
                "ok": proc.returncode == 0,
                "out": out.decode("utf-8", "replace").strip(),
                "err": err.decode("utf-8", "replace").strip(),
            }
        except Exception as exc:
            return {"ok": False, "out": "", "err": str(exc)}

    ip = await run(["curl", "-sS", "--max-time", "25", "https://check.torproject.org/api/ip"])
    checks.append({"name": "egress_ip", "ok": ip["ok"], "detail": ip["out"] or ip["err"]})
    dns = await run(["getent", "hosts", "check.torproject.org"], timeout=20)
    checks.append({"name": "dns", "ok": dns["ok"], "detail": dns["out"] or dns["err"]})

    # Fail-closed must be tested by stopping tor; that is an operator action.
    return {"ok": all(c["ok"] for c in checks), "netns": status, "checks": checks}


def public_route_required(host: str) -> bool:
    """True when Tor is mandatory for this destination."""
    return not is_private_host(host)


def build_client(
    config: Config,
    tor: TorManager,
    route: str,
    *,
    verify: bool = True,
    follow_redirects: bool = False,
) -> httpx.AsyncClient:
    if route == "direct":
        return httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            verify=verify,
            follow_redirects=follow_redirects,
            headers={"User-Agent": "Kenosys/0.1"},
        )
    if route in {"auto", "tor"}:
        if tor.ready():
            return httpx.AsyncClient(
                proxy=tor.proxy_url(),
                timeout=httpx.Timeout(45.0, connect=15.0),
                verify=verify,
                follow_redirects=follow_redirects,
                headers={"User-Agent": "Kenosys/0.1"},
            )
        if route == "tor" or str(config.get("network.tor", "strict")) == "strict":
            raise RuntimeError("Tor no está listo: petición externa bloqueada (fail-closed)")
    return httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0),
        verify=verify,
        follow_redirects=follow_redirects,
        headers={"User-Agent": "Kenosys/0.1"},
    )
