"""HTTP replay and flow capture shared by Repeater, Intruder and the proxy."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from ..config import Config
from ..models import Case, Flow
from ..network import TorManager, build_client
from ..schemas import RepeaterRequest
from ..util import host_from_url, is_private_host, scope_contains, sha256_text

HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


def flow_view(row: Flow, bodies: bool = True) -> dict[str, Any]:
    data = {
        "id": row.id,
        "case_id": row.case_id,
        "intruder_run_id": row.intruder_run_id,
        "upstream_host": row.upstream_host,
        "scheme": row.scheme,
        "method": row.method,
        "url": row.url,
        "req_headers": row.req_headers,
        "req_body": row.req_body if bodies else None,
        "req_sha256": row.req_sha256,
        "status": row.status,
        "res_headers": row.res_headers,
        "res_body": row.res_body if bodies else None,
        "res_sha256": row.res_sha256,
        "size": row.size,
        "duration_ms": row.duration_ms,
        "tags": row.tags or [],
        "captured_at": row.captured_at.isoformat() if row.captured_at else None,
    }
    return data


def validate_target(
    case: Case,
    config: Config,
    url: str,
    route: str,
    acknowledge_direct: bool,
) -> tuple[str, str]:
    """Return (route, warning) or raise ValueError."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Solo se admiten URLs http/https")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("URL sin host")
    in_scope = scope_contains(case.scope or {}, host)
    lab = str(case.mode) == "lab"
    private = is_private_host(host)

    if not in_scope and not (lab and acknowledge_direct):
        raise ValueError(f"Host fuera del alcance del caso: {host}")

    if private:
        if not (lab and acknowledge_direct):
            raise ValueError(
                "Destino privado/local: cambia el caso a modo lab y confirma ejecución directa"
            )
        return "direct", "Destino privado: ruta directa (lab)"

    if route == "direct":
        if not (lab and acknowledge_direct):
            raise ValueError("Ruta directa a Internet requiere modo lab y confirmación explícita")
        return "direct", "Ruta directa a Internet (lab, no anónima)"

    if route == "auto":
        if str(config.get("network.tor", "strict")) == "strict":
            return "tor", ""
        return "direct", ""
    if route == "tor":
        return "tor", ""
    raise ValueError(f"Ruta desconocida: {route}")


async def send_http(
    db: Session,
    case: Case,
    req: RepeaterRequest,
    config: Config,
    tor: TorManager,
    *,
    tags: list[str] | None = None,
    intruder_run_id: str | None = None,
) -> Flow:
    route, warning = validate_target(
        case, config, req.url, req.route, req.acknowledge_direct
    )
    headers = {k: v for k, v in (req.headers or {}).items() if k.lower() not in HOP_HEADERS}
    method = req.method.upper()
    body = req.body if method not in {"GET", "HEAD"} else None
    body_bytes = body.encode("utf-8") if body is not None else None
    parsed = urlsplit(req.url)
    started = time.perf_counter()
    res_body = None
    res_headers: dict[str, str] = {}
    status = None
    error = None
    try:
        client = build_client(
            config,
            tor,
            route,
            verify=req.tls_verify,
            follow_redirects=req.follow_redirects,
        )
        async with client:
            response = await client.request(
                method,
                req.url,
                headers=headers,
                content=body_bytes,
            )
            status = response.status_code
            res_headers = {k: v for k, v in response.headers.items()}
            raw = response.content
            limit = int(config.get("interceptor.max_body_bytes", 1024 * 1024))
            if len(raw) > limit:
                res_body = raw[:limit].decode("utf-8", "replace") + "\n… cuerpo truncado …"
            else:
                res_body = raw.decode("utf-8", "replace")
    except Exception as exc:
        error = str(exc)
    duration_ms = int((time.perf_counter() - started) * 1000)
    all_tags = list(tags or [])
    if warning:
        all_tags.append("warning")
    if error:
        all_tags.append("error")
    final_body = (res_body or "") + f"\n\n[error] {error}" if error else res_body
    flow = Flow(
        case_id=case.id,
        intruder_run_id=intruder_run_id,
        upstream_host=host_from_url(req.url) or parsed.netloc,
        scheme=parsed.scheme,
        method=method,
        url=req.url,
        req_headers=headers,
        req_body=(body[: int(config.get("interceptor.max_body_bytes", 1024 * 1024))] if body else None),
        req_sha256=sha256_text(body_bytes),
        status=status,
        res_headers=res_headers,
        res_body=final_body,
        res_sha256=sha256_text(final_body),
        size=len(final_body.encode("utf-8")) if final_body else 0,
        duration_ms=duration_ms,
        tags=all_tags,
        captured_at=datetime.now(UTC),
    )
    db.add(flow)
    db.commit()
    db.refresh(flow)
    return flow
