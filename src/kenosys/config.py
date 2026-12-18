"""Canonical TOML configuration and runtime files.

The TOML file is the source of truth. The GUI edits it through the API, but a
human can always open it with an editor and the next request sees the change.
"""

from __future__ import annotations

import copy
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import tomli_w

APP_NAME = "Kenosys"
CONFIG_VERSION = 1

DEFAULT_CONFIG: dict[str, Any] = {
    "app": {
        "name": APP_NAME,
        "port": 8766,
        "host": "auto",  # auto | 127.0.0.1 | a concrete address
        "open_browser": True,
        "developer": False,
        "max_request_bytes": 4 * 1024 * 1024,
    },
    "database": {
        "url": "postgresql+psycopg://kenosys@127.0.0.1:5432/kenosys",
    },
    "opencode": {
        "url": "http://127.0.0.1:49374",
        "command": "",  # empty: discover from PATH
        "master_session": "Kenosys",
        "session_per_case": True,
        "agent": "K3n0s",
        "model": "",
        "directory": "",
        "timeout_seconds": 60,
    },
    "security": {
        "bind": "tailscale",  # tailscale | loopback | any
        "allowed_hosts": [],
        "allowed_host_suffixes": [".ts.net", ".local", ".lan"],
        "session_hours": 24,
    },
    "network": {
        "tor": "strict",  # strict | off
        "manage_tor": True,
        "autostart": True,
        "socks_port": 9050,
        "trans_port": 9040,
        "dns_port": 5353,
        "control_port": 9051,
        "netns": "kns",
        "leak_check_on_start": True,
        "allow_direct_lab": False,
        "bridges": [],
    },
    "interceptor": {
        "listen_host": "auto",
        "port": 8080,
        "mode": "regular",  # regular | upstream | transparent
        "upstream": "socks5://127.0.0.1:9050",
        "proxyauth": "",
        "max_body_bytes": 1024 * 1024,
        "ca_dir": "",
        "intruder": {
            "max_rate": 4,
            "max_requests": 100,
            "delay_ms": 300,
            "jitter_ms": 150,
            "require_approval": True,
            "stop_on": ["lockout", "status_429_burst", "identical_3"],
        },
    },
    "history": {
        "retention_days": 7,
        "delete_on_exit": False,
        "purge": ["session", "cache", "flows"],
    },
    "ui": {
        "theme": "noir",
        "accent": "#a3b23f",
        "density": "comfortable",
        "tabs": ["consola", "globo", "blackboard", "interceptor"],
        "globe": {
            "engine": "maplibre",
            "style": "satellite",
            "projection": "globe",
        },
    },
    "modes": {
        "recon": {"enabled": True, "tools": ["nmap", "httpx", "dig"]},
        "web": {"enabled": True, "tools": ["curl", "ffuf", "nuclei"]},
        "host": {"enabled": True, "tools": ["ssh"]},
        "osint": {"enabled": True, "tools": ["whois", "dig", "curl"]},
        "geo": {"enabled": True, "tools": []},
        "ops": {"enabled": True, "tools": []},
        "lab": {"enabled": True, "tools": ["*"]},
        "report": {"enabled": True, "tools": []},
    },
}


def _xdg(env: str, fallback: str) -> Path:
    root = os.environ.get(env)
    if root:
        return Path(root).expanduser()
    return Path(fallback).expanduser()


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", "~/.config") / "kenosys"


def state_dir() -> Path:
    return _xdg("XDG_STATE_HOME", "~/.local/state") / "kenosys"


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", "~/.local/share") / "kenosys"


CONFIG_PATH = config_dir() / "config.toml"
RUNTIME_PATH = state_dir() / "runtime.json"
PID_PATH = state_dir() / "kenosys.pid"
LOG_PATH = state_dir() / "kenosys.log"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _strip_empty(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_empty(v) for k, v in value.items() if v != "" or k in {"url", "command"}}
    return value


def tailscale_ip() -> str | None:
    """Read the tailnet address without touching Tailscale configuration."""
    try:
        out = subprocess.run(
            ["ip", "-4", "-o", "addr", "show", "dev", "tailscale0"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)/", out)
    return match.group(1) if match else None


def _fqdn() -> str:
    try:
        return socket.getfqdn().split(".")[0]
    except OSError:
        return socket.gethostname()


class Config:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONFIG_PATH
        self.values: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load_error: str | None = None
        self.load()

    # ------------------------------------------------------------------ load
    def load(self) -> None:
        self.values = copy.deepcopy(DEFAULT_CONFIG)
        self.load_error = None
        if not self.path.exists():
            return
        try:
            with self.path.open("rb") as fh:
                parsed = tomllib.load(fh)
            self.values = _deep_merge(self.values, parsed)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            self.load_error = str(exc)

    def reload(self) -> None:
        self.load()

    # ------------------------------------------------------------------ save
    def as_toml(self) -> str:
        return tomli_w.dumps(self.values)

    def save(self, values: dict[str, Any] | None = None) -> None:
        if values is not None:
            self.values = _deep_merge(DEFAULT_CONFIG, values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(self.as_toml(), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)
        os.chmod(self.path, 0o600)
        self.load_error = None

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.values
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        node = self.values
        parts = dotted.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    # --------------------------------------------------------------- runtime
    @property
    def state_dir(self) -> Path:
        return state_dir()

    @property
    def data_dir(self) -> Path:
        return data_dir()

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def tmp_dir(self) -> Path:
        return Path("/run/kenosys/tmp") if os.access("/run/kenosys", os.W_OK) else self.data_dir / "tmp"

    @property
    def log_path(self) -> Path:
        return LOG_PATH

    @property
    def pid_path(self) -> Path:
        return PID_PATH

    @property
    def runtime_path(self) -> Path:
        return RUNTIME_PATH

    @property
    def database_url(self) -> str:
        env = os.environ.get("KENOSYS_DATABASE_URL")
        if env:
            return env
        return str(self.get("database.url", DEFAULT_CONFIG["database"]["url"]))

    @property
    def host(self) -> str:
        configured = str(self.get("app.host", "auto"))
        if configured != "auto":
            return configured
        if str(self.get("security.bind", "tailscale")) == "tailscale":
            return tailscale_ip() or "127.0.0.1"
        return "127.0.0.1"

    @property
    def port(self) -> int:
        return int(self.get("app.port", 8766))

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def allowed_hosts(self) -> set[str]:
        hosts = {
            "127.0.0.1",
            "localhost",
            "::1",
            socket.gethostname(),
            _fqdn(),
            f"{_fqdn()}.local",
            tailscale_ip() or "",
            self.host,
        }
        hosts.update(str(h) for h in self.get("security.allowed_hosts", []) or [])
        return {h.lower() for h in hosts if h}

    def allowed_suffixes(self) -> tuple[str, ...]:
        return tuple(str(s).lower() for s in self.get("security.allowed_host_suffixes", []) or [])

    def ensure_dirs(self) -> None:
        for path in (self.path.parent, self.state_dir, self.data_dir, self.evidence_dir, self.tmp_dir):
            path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.path.parent, 0o700)
            os.chmod(self.state_dir, 0o700)
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass

    # --------------------------------------------------------------- runtime
    def read_runtime(self) -> dict[str, Any]:
        try:
            return json.loads(self.runtime_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def write_runtime(self, **changes: Any) -> dict[str, Any]:
        self.ensure_dirs()
        current = self.read_runtime()
        current.update(changes)
        current["updated_at"] = datetime.now(UTC).isoformat()
        tmp = self.runtime_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.runtime_path)
        os.chmod(self.runtime_path, 0o600)
        return current

    def token(self) -> str:
        env = os.environ.get("KENOSYS_TOKEN")
        if env:
            return env
        return str(self.read_runtime().get("token") or "")

    def pid(self) -> int | None:
        for source in (self.pid_path, self.runtime_path):
            try:
                if source == self.pid_path:
                    return int(self.pid_path.read_text().strip())
                return int(self.read_runtime().get("pid"))
            except (OSError, TypeError, ValueError):
                continue
        return None


def load_config(path: Path | None = None) -> Config:
    return Config(path)


def atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def resolve_program(name: str) -> str | None:
    if not name:
        return None
    if os.path.isabs(name) and os.access(name, os.X_OK):
        return name
    from shutil import which

    found = which(name)
    if found:
        return found
    candidate = Path.home() / ".opencode" / "bin" / name
    if candidate.exists() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def python_executable() -> str:
    return sys.executable
