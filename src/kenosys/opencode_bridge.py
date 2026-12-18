"""Thin, generated-contract-shaped bridge to the local opencode service.

We deliberately call `opencode api ...` instead of hand-rolling auth against the
service password. The CLI already discovers the shared service, handles auth
and keeps the contract current when opencode upgrades. The bridge only knows
the paths documented in /openapi.json; nothing is scraped from the UI.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from datetime import UTC, datetime
from typing import Any

from .config import Config, resolve_program

log = logging.getLogger("kenosys.opencode")


class OpencodeError(RuntimeError):
    pass


def _ms_to_iso(value: Any) -> str | None:
    if not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC).isoformat()


class OpencodeClient:
    def __init__(self, config: Config) -> None:
        self.config = config

    @property
    def program(self) -> str | None:
        return resolve_program(str(self.config.get("opencode.command", "") or "opencode"))

    @property
    def available(self) -> bool:
        return bool(self.program)

    def _env(self) -> dict[str, str]:
        env = {
            "HOME": os.environ.get("HOME", ""),
            "PATH": os.environ.get("PATH", ""),
            "NO_COLOR": "1",
            "TERM": "dumb",
            "OPENCODE": "1",
        }
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "LANG", "LC_ALL"):
            if key in os.environ:
                env[key] = os.environ[key]
        return env

    async def _run(self, args: list[str], timeout: float | None = None) -> Any:
        program = self.program
        if not program:
            raise OpencodeError("El binario de opencode no está en PATH")
        timeout = timeout or float(self.config.get("opencode.timeout_seconds", 60))
        cmd = [program, "api", *args]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._env(),
            )
        except OSError as exc:
            raise OpencodeError(f"No se pudo lanzar opencode: {exc}") from exc
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise OpencodeError(f"opencode api tardó más de {timeout:.0f}s") from exc
        text = stdout.decode("utf-8", "replace").strip()
        err = stderr.decode("utf-8", "replace").strip()
        if proc.returncode != 0:
            raise OpencodeError(err or text or f"opencode api exited {proc.returncode}")
        if not text:
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Some CLI versions print a log line before the payload. Keep the
            # last JSON object rather than failing the whole console.
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line.startswith("{") or line.startswith("["):
                    try:
                        return json.loads(line)
                    except json.JSONDecodeError:
                        continue
            raise OpencodeError(f"Respuesta no JSON de opencode: {text[:300]}")

    async def info(self) -> dict[str, Any]:
        return await self._run(["get", "/api/info"], timeout=8)

    async def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        payload = await self._run(["get", "/api/session", "--param", f"limit={limit}"], timeout=20)
        return list(payload.get("data", []))

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        try:
            payload = await self._run(["get", f"/api/session/{session_id}"], timeout=15)
        except OpencodeError:
            return None
        return payload if isinstance(payload, dict) and payload.get("id") else None

    async def create_session(
        self,
        title: str,
        directory: str,
        agent: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"title": title, "location": {"directory": directory}}
        if agent:
            body["agent"] = agent
        if model and "/" in model:
            provider, model_id = model.split("/", 1)
            body["model"] = {"providerID": provider, "id": model_id}
        payload = await self._run(
            ["post", "/api/session", "-d", json.dumps(body)], timeout=30
        )
        data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
        if not isinstance(data, dict) or not data.get("id"):
            raise OpencodeError(f"opencode no devolvió una sesión: {payload}")
        return data

    async def find_session(self, title: str) -> dict[str, Any] | None:
        sessions = await self.list_sessions(limit=200)
        for session in sessions:
            if str(session.get("title", "")).strip().lower() == title.strip().lower():
                return session
        return None

    async def ensure_session(
        self,
        title: str,
        directory: str,
        agent: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        found = await self.find_session(title)
        if found:
            return found
        return await self.create_session(title, directory, agent=agent, model=model)

    async def prompt(self, session_id: str, text: str, resume: bool | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"text": text}
        if resume is not None:
            body["resume"] = resume
        return await self._run(
            [
                "post",
                f"/api/session/{session_id}/prompt",
                "-d",
                json.dumps(body),
            ],
            timeout=45,
        )

    async def delete_session(self, session_id: str) -> None:
        try:
            await self._run(["delete", f"/api/session/{session_id}"], timeout=15)
        except OpencodeError:
            pass

    async def interrupt(self, session_id: str) -> dict[str, Any]:
        return await self._run(
            ["post", f"/api/session/{session_id}/interrupt", "-d", "{}"], timeout=15
        )

    async def messages(self, session_id: str, limit: int = 80) -> list[dict[str, Any]]:
        payload = await self._run(
            [
                "get",
                f"/api/session/{session_id}/message",
                "--param",
                f"limit={limit}",
                "--param",
                "order=asc",
            ],
            timeout=30,
        )
        return list(payload.get("data", []))

    async def agents(self) -> list[dict[str, Any]]:
        payload = await self._run(["get", "/api/agent"], timeout=15)
        return list(payload.get("data", payload if isinstance(payload, list) else []))

    async def providers(self) -> list[dict[str, Any]]:
        payload = await self._run(["get", "/api/provider"], timeout=15)
        return list(payload.get("data", payload if isinstance(payload, list) else []))

    async def models(self) -> list[dict[str, Any]]:
        payload = await self._run(["get", "/api/model"], timeout=15)
        return list(payload.get("data", payload if isinstance(payload, list) else []))

    async def health(self) -> dict[str, Any]:
        if not self.available:
            return {"ok": False, "detail": "opencode no encontrado en PATH"}
        try:
            info = await self.info()
            return {
                "ok": True,
                "version": info.get("version"),
                "pid": info.get("pid"),
                "urls": info.get("urls", []),
            }
        except Exception as exc:
            return {"ok": False, "detail": str(exc)}


def normalize_messages(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for message in raw:
        kind = message.get("type")
        created = message.get("time", {}).get("created")
        base = {
            "id": message.get("id"),
            "at": _ms_to_iso(created),
            "role": kind if kind in {"user", "assistant"} else "system",
        }
        if kind == "user":
            base.update(
                {
                    "text": message.get("text", ""),
                    "files": [
                        {"name": f.get("name") or f.get("path") or "archivo"}
                        for f in message.get("files", [])
                    ],
                }
            )
            out.append(base)
            continue
        if kind == "assistant":
            texts: list[str] = []
            tools: list[dict[str, Any]] = []
            reasoning: list[str] = []
            for part in message.get("content", []):
                ptype = part.get("type")
                if ptype == "text" and part.get("text"):
                    texts.append(part["text"])
                elif ptype == "reasoning" and part.get("text"):
                    reasoning.append(part["text"])
                elif ptype == "tool":
                    state = part.get("state") or {}
                    tools.append(
                        {
                            "id": part.get("id"),
                            "name": part.get("name"),
                            "status": state.get("status", "unknown"),
                            "input": state.get("input", {}),
                            "output": state.get("output") or state.get("content"),
                        }
                    )
            base.update(
                {
                    "text": "\n\n".join(texts).strip(),
                    "reasoning": "\n\n".join(reasoning).strip(),
                    "tools": tools,
                    "finish": message.get("finish"),
                    "model": message.get("model"),
                    "cost": message.get("cost"),
                    "tokens": message.get("tokens"),
                }
            )
            out.append(base)
            continue
        # synthetic / system / shell / compaction: keep a compact representation
        text = message.get("text") or ""
        if not text:
            text = json.dumps(message.get("content", ""), ensure_ascii=False)[:2000]
        base.update({"text": str(text), "kind": kind})
        out.append(base)
    return out


def session_is_busy(session: dict[str, Any]) -> bool:
    time = session.get("time") or {}
    busy = time.get("busy")
    idle = time.get("idle")
    return bool(busy and (not idle or busy > idle))


def session_view(session: dict[str, Any]) -> dict[str, Any]:
    time = session.get("time") or {}
    return {
        "id": session.get("id"),
        "title": session.get("title"),
        "agent": session.get("agent"),
        "model": session.get("model"),
        "directory": (session.get("location") or {}).get("directory"),
        "created_at": _ms_to_iso(time.get("created")),
        "updated_at": _ms_to_iso(time.get("updated")),
        "busy": session_is_busy(session),
        "outcome": session.get("outcome"),
        "tokens": session.get("tokens"),
        "cost": session.get("cost"),
    }
