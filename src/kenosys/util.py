"""Small shared helpers: slugs, hashes, scope matching and audit."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import unicodedata
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from .models import Audit

PRIVATE_NETS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value[:80] or "caso"


def sha256_text(value: str | bytes | None) -> str | None:
    if value is None:
        return None
    data = value.encode() if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def is_private_host(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if host in {"localhost", "localhost.localdomain"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(ip in net for net in PRIVATE_NETS)


def host_from_url(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().strip(".")
    except ValueError:
        return ""


def scope_contains(scope: dict[str, Any], host: str) -> bool:
    host = (host or "").lower().strip(".")
    if not host:
        return False
    domains = [str(d).lower().strip(".") for d in scope.get("domains", [])]
    ips = [str(i).lower() for i in scope.get("ips", [])]
    urls = [str(u) for u in scope.get("urls", [])]
    for domain in domains:
        domain = domain.removeprefix("*.").strip(".")
        if host == domain or host.endswith("." + domain):
            return True
    if host in ips:
        return True
    for url in urls:
        candidate = host_from_url(url)
        if candidate and (host == candidate or host.endswith("." + candidate)):
            return True
    return False


def scope_summary(scope: dict[str, Any]) -> str:
    parts = []
    for key in ("domains", "ips", "urls"):
        values = scope.get(key) or []
        if values:
            parts.append(f"{key}: {', '.join(str(v) for v in values)}")
    return " · ".join(parts) or "sin alcance declarado"


def audit(
    db: Session,
    action: str,
    *,
    actor: str = "operator",
    resource: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> Audit:
    row = Audit(
        at=datetime.now(UTC),
        actor=actor,
        action=action,
        resource=resource,
        detail=detail or {},
        ip=ip,
    )
    db.add(row)
    return row
