"""Command line: ``kenosys on|off|status``.

The same command accepts the dictation spelling ``kenosis`` and short phrases
such as "arranca kenosys", "activa modo kenosys" or "apaga kenosys". Kenosys is
a local service; the web app binds to the tailnet address so the operator's
other devices can open it with normal Tailscale connectivity.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from .auth import new_token
from .config import Config, load_config

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
VENV_PY = ROOT / ".venv" / "bin" / "python"

ON_WORDS = {
    "on",
    "arranca",
    "arrancar",
    "arranque",
    "activa",
    "activar",
    "inicia",
    "iniciar",
    "enciende",
    "encender",
    "start",
    "up",
    "abre",
    "abrir",
    "entra",
    "entrar",
}
OFF_WORDS = {
    "off",
    "apaga",
    "apagar",
    "deten",
    "detener",
    "para",
    "parar",
    "sal",
    "salir",
    "cierra",
    "cerrar",
    "stop",
    "down",
    "desconecta",
    "desconectar",
}
STATUS_WORDS = {"status", "estado", "info"}
COMMANDS = {"on", "off", "status", "restart", "open", "logs", "desktop", "help"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-záéíóúüñ]+", text.lower())


def command_for(argv: list[str]) -> str:
    if not argv:
        return "on"
    if any(arg in {"-h", "--help", "help", "ayuda"} for arg in argv):
        return "help"
    if any(arg in {"-V", "--version"} for arg in argv):
        return "version"
    text = " ".join(argv).replace("kenosis", "kenosys")
    words = _words(text)
    if not words:
        return "on"
    # A bare command wins.
    for word in words:
        if word in COMMANDS:
            return word
    hits: list[tuple[int, str]] = []
    for index, word in enumerate(words):
        if word in ON_WORDS:
            hits.append((index, "on"))
        elif word in OFF_WORDS:
            hits.append((index, "off"))
        elif word in STATUS_WORDS:
            hits.append((index, "status"))
    if hits:
        hits.sort()
        return hits[0][1]
    return "help"


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pid_is_kenosys(pid: int) -> bool:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
    except OSError:
        return False
    return "kenosys.app" in raw or "kenosys" in raw and "uvicorn" in raw


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def _http_json(url: str, token: str | None = None, timeout: float = 5) -> dict[str, Any] | None:
    request = urllib.request.Request(url)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _token_url(config: Config, token: str) -> str:
    return f"{config.url}/?token={token}"


def _desktop_url(config: Config) -> str:
    return f"http://{config.host}:6080/vnc.html?autoconnect=1&resize=scale&reconnect=1"


def _print_link(config: Config, token: str) -> None:
    print()
    print("  Kenosys activo")
    print("  ─────────────────────────────────────────────────────────")
    print(f"  Web      {_token_url(config, token)}")
    print(f"  Desktop  {_desktop_url(config)}")
    print(f"  Log      {config.log_path}")
    print("  ─────────────────────────────────────────────────────────")
    print("  kenosys status   ·   kenosys off")
    print()


def _wait_postgres(seconds: int = 15) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _port_open("127.0.0.1", 5432):
            return True
        time.sleep(0.4)
    return False


def _ensure_postgres() -> bool:
    if _port_open("127.0.0.1", 5432):
        return True
    print("· PostgreSQL no responde; intentando arrancarlo")
    subprocess.run(
        ["sudo", "systemctl", "start", "postgresql"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return _wait_postgres()


def _ensure_database(config: Config) -> None:
    from sqlalchemy.engine import make_url

    try:
        url = make_url(config.database_url)
    except Exception:
        return
    if url.get_backend_name() != "postgresql":
        return
    user = url.username or "kenosys"
    database = url.database or "kenosys"
    if not shutil.which("psql"):
        return
    check = subprocess.run(
        ["sudo", "-u", "postgres", "psql", "-tAc", f"SELECT 1 FROM pg_roles WHERE rolname='{user}'"],
        capture_output=True,
        text=True,
        check=False,
    )
    if check.stdout.strip() != "1":
        subprocess.run(
            ["sudo", "-u", "postgres", "psql", "-c", f"CREATE ROLE {user} LOGIN"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    check = subprocess.run(
        ["sudo", "-u", "postgres", "psql", "-tAc", f"SELECT 1 FROM pg_database WHERE datname='{database}'"],
        capture_output=True,
        text=True,
        check=False,
    )
    if check.stdout.strip() != "1":
        subprocess.run(
            ["sudo", "-u", "postgres", "psql", "-c", f"CREATE DATABASE {database} OWNER {user}"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    subprocess.run(
        ["sudo", "-u", "postgres", "psql", "-d", database, "-c", "CREATE EXTENSION IF NOT EXISTS postgis"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _ensure_schema(config: Config) -> bool:
    try:
        from .db import init_db

        init_db(config)
        return True
    except Exception as exc:
        print(f"✗ No se pudo preparar el esquema: {exc}")
        return False


def _ensure_frontend() -> bool:
    index = WEB / "dist" / "index.html"
    if index.is_file():
        return True
    if not shutil.which("npm"):
        print("✗ Falta npm; el frontend no se puede compilar. La API seguirá disponible.")
        return False
    if not (WEB / "node_modules").is_dir():
        print("· Instalando dependencias del frontend (solo la primera vez)")
        result = subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=WEB, check=False)
        if result.returncode != 0:
            print("✗ npm install falló; revisa web/package.json")
            return False
    print("· Compilando frontend")
    result = subprocess.run(["npm", "run", "build"], cwd=WEB, check=False)
    if result.returncode != 0 or not index.is_file():
        print("✗ La compilación del frontend falló; la API seguirá disponible.")
        return False
    return True


def _log_tail(config: Config, lines: int = 30) -> str:
    try:
        content = config.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])


def start(config: Config) -> int:
    existing = config.pid()
    if _pid_alive(existing) and _pid_is_kenosys(existing):
        runtime = config.read_runtime()
        token = str(runtime.get("token") or "")
        print("Kenosys ya está activo.")
        if token:
            _print_link(config, token)
        return 0
    config.ensure_dirs()
    if not _ensure_postgres():
        print("✗ PostgreSQL no está disponible en 127.0.0.1:5432")
        return 1
    _ensure_database(config)
    if not _ensure_schema(config):
        return 1
    _ensure_frontend()

    token = new_token()
    config.write_runtime(
        token=token,
        pid=0,
        host=config.host,
        port=config.port,
        url=config.url,
        version="0.1.0",
        started_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        config_path=str(config.path),
    )

    env = os.environ.copy()
    env["KENOSYS_TOKEN"] = token
    env["KENOSYS_PROJECT_DIR"] = str(ROOT)
    env["PATH"] = f"{ROOT / '.venv' / 'bin'}:{env.get('PATH', '')}"
    pythonpath = str(ROOT / "src")
    if env.get("PYTHONPATH"):
        pythonpath = f"{pythonpath}:{env['PYTHONPATH']}"
    env["PYTHONPATH"] = pythonpath

    config.log_path.parent.mkdir(parents=True, exist_ok=True)
    log = config.log_path.open("ab")
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "kenosys.app:app",
        "--host",
        config.host,
        "--port",
        str(config.port),
        "--no-access-log",
        "--log-level",
        "info",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=ROOT,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    log.close()
    config.write_runtime(pid=proc.pid, token=token)

    deadline = time.time() + 30
    healthy = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if _http_json(f"{config.url}/healthz", timeout=1):
            healthy = True
            break
        time.sleep(0.4)
    if not healthy:
        print("✗ Kenosys no respondió a tiempo. Últimas líneas del log:")
        print(_log_tail(config))
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass
        config.pid_path.unlink(missing_ok=True)
        config.runtime_path.unlink(missing_ok=True)
        return 1

    _print_link(config, token)
    if bool(config.get("app.open_browser", True)) and (
        os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")
    ):
        try:
            webbrowser.open(_token_url(config, token))
        except Exception:
            pass
    return 0


def stop(config: Config) -> int:
    pid = config.pid()
    if not _pid_alive(pid):
        print("Kenosys no está activo.")
        config.pid_path.unlink(missing_ok=True)
        return 0
    assert pid is not None
    if not _pid_is_kenosys(pid):
        print(f"✗ El PID {pid} no parece ser Kenosys; no lo toco.")
        return 1
    print(f"· Deteniendo Kenosys (PID {pid})")
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        print(f"✗ No se pudo enviar SIGTERM: {exc}")
        return 1
    deadline = time.time() + 12
    while time.time() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.3)
    if _pid_alive(pid):
        print("· No cerró a tiempo; enviando SIGKILL")
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    config.pid_path.unlink(missing_ok=True)
    config.runtime_path.unlink(missing_ok=True)
    print("Kenosys detenido.")
    return 0


def status(config: Config) -> int:
    pid = config.pid()
    runtime = config.read_runtime()
    token = str(runtime.get("token") or "")
    alive = _pid_alive(pid) and bool(pid) and _pid_is_kenosys(int(pid))
    print()
    print("  Kenosys · estado")
    print("  ─────────────────────────────────────────────────────────")
    print(f"  Proceso    {'activo' if alive else 'detenido'}" + (f" (PID {pid})" if alive else ""))
    info = _http_json(f"{config.url}/api/version", token=token, timeout=4) if alive else None
    if info:
        print(f"  Web        {_token_url(config, token) if token else config.url}")
        tor = info.get("tor") or {}
        db = info.get("database") or {}
        oc = info.get("opencode") or {}
        netns = info.get("netns") or {}
        desktop = info.get("desktop") or {}
        print(f"  PostgreSQL {'ok' if db.get('ok') else 'fallo'} · {db.get('server') or db.get('detail', '—')}")
        print(f"  PostGIS    {db.get('postgis') or '—'}")
        print(f"  Tor        {tor.get('detail', '—')} · SOCKS {'sí' if tor.get('socks') else 'no'}")
        print(f"  Netns      {netns.get('detail', '—')}")
        print(f"  opencode   {'ok' if oc.get('ok') else 'no'} · {oc.get('version') or oc.get('detail', '—')}")
        print(f"  noVNC      {'abierto' if desktop.get('open') else 'cerrado'} · {desktop.get('url') or '—'}")
    else:
        print(f"  Web        {config.url}")
        print(f"  PostgreSQL {'escuchando' if _port_open('127.0.0.1', 5432) else 'no responde'}")
        print(f"  Tor        {'SOCKS 9050 abierto' if _port_open('127.0.0.1', 9050) else 'inactivo'}")
        print(f"  noVNC      {'puerto 6080 abierto' if _port_open(config.host, 6080) else 'cerrado'}")
    print("  ─────────────────────────────────────────────────────────")
    print(f"  Log        {config.log_path}")
    print()
    return 0


def logs(config: Config) -> int:
    try:
        content = config.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        print("Todavía no hay log.")
        return 1
    print("\n".join(content[-80:]))
    return 0


def desktop(config: Config) -> int:
    print(_desktop_url(config))
    print("(servicio noVNC existente; no se reconstruye)")
    return 0


def _help() -> int:
    print(
        """Kenosys · banco de trabajo local

  kenosys on        arranca API + web en la IP del tailnet
  kenosys off       detiene el proceso
  kenosys status    estado de proceso, Postgres, Tor, opencode y noVNC
  kenosys restart   off + on
  kenosys open      imprime la URL con token de la sesión activa
  kenosys logs      últimas líneas del log
  kenosys desktop   imprime el enlace noVNC

También acepta "kenosis" y frases como:
  arranca kenosys · activa modo kenosys · entra en kenosis
  apaga kenosys · sal de kenosys · para kenosis
"""
    )
    return 0


def _require_venv(argv: list[str]) -> None:
    if not VENV_PY.is_file():
        return
    try:
        same = Path(sys.executable).resolve() == VENV_PY.resolve()
    except OSError:
        same = False
    if same or os.environ.get("KENOSYS_REEXEC") == "1":
        return
    env = os.environ.copy()
    env["KENOSYS_REEXEC"] = "1"
    env["PYTHONPATH"] = str(ROOT / "src") + (f":{env['PYTHONPATH']}" if env.get("PYTHONPATH") else "")
    os.execve(str(VENV_PY), [str(VENV_PY), "-m", "kenosys.cli", *argv], env)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    _require_venv(raw)
    command = command_for(raw)
    if command == "version":
        print("kenosys 0.1.0")
        return 0
    if command == "help":
        return _help()
    config = load_config()
    if command == "on":
        return start(config)
    if command == "off":
        return stop(config)
    if command == "status":
        return status(config)
    if command == "restart":
        stop(config)
        return start(config)
    if command == "open":
        runtime = config.read_runtime()
        token = str(runtime.get("token") or "")
        if not token or not _pid_alive(config.pid()):
            print("Kenosys no está activo. Ejecuta `kenosys on`.")
            return 1
        print(_token_url(config, token))
        return 0
    if command == "logs":
        return logs(config)
    if command == "desktop":
        return desktop(config)
    return _help()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
