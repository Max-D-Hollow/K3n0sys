"""Token, Host and Origin enforcement.

Kenosys deliberately has no user accounts. The trust boundary is the Tailscale
network plus a per-run bearer token. Host/Origin checks stop a browser on
another origin from driving the API even if it somehow learns the token.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

PUBLIC_PREFIXES = (
    "/assets/",
    "/static/",
    "/lab/",
    "/favicon",
    "/manifest",
)
PUBLIC_EXACT = {"/", "/healthz", "/ca", "/docs", "/redoc", "/openapi.json"}


class HostPolicy:
    def __init__(self, hosts: Callable[[], set[str]], suffixes: Callable[[], tuple[str, ...]]) -> None:
        self._hosts = hosts
        self._suffixes = suffixes
        self._cache: tuple[set[str], tuple[str, ...]] | None = None

    def refresh(self) -> None:
        self._cache = None

    def _current(self) -> tuple[set[str], tuple[str, ...]]:
        if self._cache is None:
            self._cache = (self._hosts(), self._suffixes())
        return self._cache

    def allows(self, host: str) -> bool:
        host = (host or "").strip().lower()
        if not host:
            return False
        if host.startswith("["):  # IPv6 literal
            host = host[1:].split("]")[0]
        elif host.count(":") == 1:
            host = host.rsplit(":", 1)[0]
        hosts, suffixes = self._current()
        if host in hosts:
            return True
        return any(host.endswith(suffix) for suffix in suffixes)


class AuthMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        token_provider: Callable[[], str],
        policy: HostPolicy,
        max_body_bytes: Callable[[], int],
    ) -> None:
        self.app = app
        self.token_provider = token_provider
        self.policy = policy
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}

        async def deny(status: int, code: str, detail: str) -> None:
            body = json.dumps({"error": code, "detail": detail}).encode()
            messages: list[Message] = [
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"cache-control", b"no-store"),
                        (b"www-authenticate", b'Bearer realm="kenosys"'),
                    ],
                },
                {"type": "http.response.body", "body": body},
            ]
            for message in messages:
                await send(message)

        host = headers.get("host", "")
        if not self.policy.allows(host):
            await deny(403, "bad_host", "Host no permitido")
            return

        origin = headers.get("origin")
        if origin:
            try:
                parsed = urlsplit(origin)
            except ValueError:
                await deny(403, "bad_origin", "Origin inválido")
                return
            if parsed.scheme not in {"http", "https"} or not self.policy.allows(parsed.netloc):
                await deny(403, "bad_origin", "Origin no permitido")
                return

        is_public = path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)
        if not is_public and not path.startswith("/api"):
            is_public = True  # unknown non-API path: let 404 happen

        if not is_public:
            token = self.token_provider()
            supplied = ""
            auth = headers.get("authorization", "")
            if auth.lower().startswith("bearer "):
                supplied = auth[7:].strip()
            elif headers.get("x-kenosys-token"):
                supplied = headers["x-kenosys-token"].strip()
            elif path == "/api/events":
                supplied = (parse_qs(scope.get("query_string", b"").decode()).get("token") or [""])[0]
            if not token or not supplied or not secrets.compare_digest(token, supplied):
                await deny(401, "unauthorized", "Token requerido")
                return

        content_length = headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > self.max_body_bytes():
                    await deny(413, "too_large", "Cuerpo de petición demasiado grande")
                    return
            except ValueError:
                pass

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw = list(message.get("headers", []))
                raw.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"permissions-policy", b"microphone=(self), camera=(), geolocation=()"),
                        (b"cross-origin-opener-policy", b"same-origin"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                            b"img-src 'self' data: blob:; font-src 'self' data:; "
                            b"connect-src 'self'; worker-src 'self' blob:; "
                            b"child-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'",
                        ),
                    ]
                )
                message["headers"] = raw
            await send(message)

        await self.app(scope, receive, send_wrapper)


def new_token() -> str:
    return secrets.token_urlsafe(36)
