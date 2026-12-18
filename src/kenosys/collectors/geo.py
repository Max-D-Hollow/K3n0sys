"""Passive geo/exposure collectors.

Everything that leaves the machine goes through Tor when the network policy is
strict. If Tor is not ready, the collector refuses to run instead of silently
falling back to a direct query.
"""

from __future__ import annotations

import ipaddress
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Config
from ..models import Asset, Case, GeoFeature
from ..network import TorManager, build_client
from ..schemas import GeoResolveRequest
from ..util import audit, is_private_host

LAYER_META = [
    ("assets", "Activos del caso", "caso"),
    ("infra", "Infraestructura", "ipwho.is + Shodan InternetDB"),
    ("exposure", "Exposición", "Shodan InternetDB (puertos/CVEs)"),
    ("air", "Aéreo", "OpenSky / airplanes.live"),
    ("sea", "Marítimo", "AISStream"),
    ("space", "Espacio", "Celestrak TLE"),
    ("cables", "Cables", "TeleGeography"),
    ("events", "Eventos", "GDELT / ACLED / UCDP"),
    ("cameras", "Cámaras públicas", "Windy Webcams"),
]


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


async def _dns_a(config: Config, tor: TorManager, domain: str) -> list[str]:
    client = build_client(config, tor, "auto")
    try:
        async with client:
            response = await client.get(
                "https://cloudflare-dns.com/dns-query",
                params={"name": domain, "type": "A"},
                headers={"Accept": "application/dns-json"},
            )
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        raise RuntimeError(f"No se pudo resolver {domain} por DoH/Tor: {exc}") from exc
    answers = data.get("Answer") or []
    return [str(a.get("data")) for a in answers if a.get("type") == 1]


async def _ipwhois(config: Config, tor: TorManager, ip: str) -> dict[str, Any]:
    client = build_client(config, tor, "auto")
    try:
        async with client:
            response = await client.get(f"https://ipwho.is/{ip}", timeout=25)
            if response.status_code != 200:
                return {"error": f"ipwho.is HTTP {response.status_code}"}
            return response.json()
    except Exception as exc:
        return {"error": str(exc)}


async def _shodan_internetdb(config: Config, tor: TorManager, ip: str) -> dict[str, Any]:
    client = build_client(config, tor, "auto")
    try:
        async with client:
            response = await client.get(f"https://internetdb.shodan.io/{ip}", timeout=25)
            if response.status_code == 404:
                return {"error": "sin datos en InternetDB"}
            if response.status_code != 200:
                return {"error": f"InternetDB HTTP {response.status_code}"}
            return response.json()
    except Exception as exc:
        return {"error": str(exc)}


def _upsert_feature(
    db: Session,
    case_id: str,
    layer: str,
    ext_id: str,
    lat: float,
    lon: float,
    props: dict[str, Any],
) -> GeoFeature:
    row = db.scalar(
        select(GeoFeature).where(
            GeoFeature.case_id == case_id,
            GeoFeature.layer == layer,
            GeoFeature.ext_id == ext_id,
        )
    )
    if row is None:
        row = GeoFeature(case_id=case_id, layer=layer, ext_id=ext_id, lat=lat, lon=lon, props=props)
        db.add(row)
        db.flush()
    else:
        row.lat = lat
        row.lon = lon
        row.props = props
        row.fetched_at = datetime.now(UTC)
    return row


def _upsert_asset(db: Session, case_id: str, kind: str, value: str, **kwargs: Any) -> Asset:
    row = db.scalar(
        select(Asset).where(Asset.case_id == case_id, Asset.kind == kind, Asset.value == value)
    )
    if row is None:
        row = Asset(case_id=case_id, kind=kind, value=value, **kwargs)
        db.add(row)
        db.flush()
    else:
        for key, val in kwargs.items():
            if val is None:
                continue
            if key == "attrs" and isinstance(val, dict):
                setattr(row, key, {**(row.attrs or {}), **val})
            else:
                setattr(row, key, val)
    return row


async def resolve_target(
    db: Session,
    case: Case,
    req: GeoResolveRequest,
    config: Config,
    tor: TorManager,
) -> dict[str, Any]:
    value = req.value.strip()
    kind = req.kind
    if kind == "auto":
        kind = "ip" if _is_ip(value) else "domain"
    ips: list[str] = [value] if kind == "ip" else []
    if kind == "domain":
        ips = await _dns_a(config, tor, value)
        if not ips:
            raise RuntimeError(f"{value} no resolvió a ninguna A")

    results = []
    for ip in ips[:4]:
        private = is_private_host(ip)
        if private:
            geo: dict[str, Any] = {"private": True, "source": "local"}
            exposure: dict[str, Any] = {"detail": "dirección privada: no se consulta InternetDB"}
        else:
            geo = await _ipwhois(config, tor, ip)
            exposure = await _shodan_internetdb(config, tor, ip)
        lat = geo.get("latitude")
        lon = geo.get("longitude")
        props = {
            "ip": ip,
            "kind": kind,
            "value": value,
            "geo": geo,
            "exposure": exposure,
            "fetched_at": datetime.now(UTC).isoformat(),
        }
        feature = None
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            feature = _upsert_feature(db, case.id, "infra", f"ip:{ip}", float(lat), float(lon), props)
            _upsert_feature(
                db,
                case.id,
                "exposure",
                f"ip:{ip}",
                float(lat),
                float(lon),
                {
                    "ip": ip,
                    "ports": exposure.get("ports", []),
                    "vulns": exposure.get("vulns", []),
                    "hostnames": exposure.get("hostnames", []),
                    "tags": exposure.get("tags", []),
                },
            )
        if req.add_asset:
            has_coords = isinstance(lat, (int, float)) and isinstance(lon, (int, float))
            ip_attrs: dict[str, Any] = {"last_attempt": geo, "exposure": exposure}
            ip_kwargs: dict[str, Any] = {"attrs": ip_attrs}
            if has_coords:
                ip_kwargs.update(
                    label=geo.get("city") or (ip if kind == "ip" else value),
                    lat=float(lat),
                    lon=float(lon),
                )
            _upsert_asset(db, case.id, "ip", ip, **ip_kwargs)
            if kind == "domain":
                domain_attrs: dict[str, Any] = {"resolved_ips": ips}
                if has_coords:
                    domain_attrs.update(geo=geo, exposure=exposure)
                _upsert_asset(db, case.id, "domain", value, label=value, attrs=domain_attrs)
        results.append(
            {
                "ip": ip,
                "private": private,
                "feature": (
                    {"id": feature.id, "layer": feature.layer, "lat": feature.lat, "lon": feature.lon}
                    if feature is not None
                    else None
                ),
                "geo": geo,
                "exposure": exposure,
            }
        )
    audit(
        db,
        "geo.resolve",
        resource=f"case:{case.id}",
        detail={"value": value, "kind": kind, "ips": ips, "through_tor": tor.ready()},
    )
    db.commit()
    return {"value": value, "kind": kind, "ips": ips, "results": results}


def layers(db: Session, case_id: str) -> list[dict[str, Any]]:
    counts = {
        "assets": db.query(Asset).filter(Asset.case_id == case_id, Asset.lat.isnot(None)).count(),
    }
    for layer, _label, _source in LAYER_META:
        if layer == "assets":
            continue
        counts[layer] = (
            db.query(GeoFeature)
            .filter(GeoFeature.case_id == case_id, GeoFeature.layer == layer)
            .count()
        )
    out = []
    for layer, label, source in LAYER_META:
        count = counts.get(layer, 0)
        if layer == "assets":
            detail = f"{count} con coordenadas"
            ready = True
        elif layer in {"air", "sea", "space", "cables", "events", "cameras"}:
            ready = False
            detail = "proveedor no configurado"
        else:
            ready = count > 0
            detail = f"{count} features" if count else "sin datos: resuelve una IP"
        out.append({"id": layer, "label": label, "source": source, "count": count, "ready": ready, "detail": detail})
    return out


def features(
    db: Session,
    case_id: str,
    bbox: tuple[float, float, float, float] | None = None,
    active_layers: set[str] | None = None,
) -> dict[str, Any]:
    layers_active = active_layers or {"assets", "infra", "exposure"}
    out: list[dict[str, Any]] = []
    if "assets" in layers_active:
        query = db.query(Asset).filter(Asset.case_id == case_id, Asset.lat.isnot(None), Asset.lon.isnot(None))
        if bbox:
            min_lon, min_lat, max_lon, max_lat = bbox
            query = query.filter(Asset.lat >= min_lat, Asset.lat <= max_lat, Asset.lon >= min_lon, Asset.lon <= max_lon)
        for asset in query.limit(2000):
            out.append(
                {
                    "id": f"asset:{asset.id}",
                    "layer": "assets",
                    "kind": asset.kind,
                    "value": asset.value,
                    "label": asset.label or asset.value,
                    "lat": asset.lat,
                    "lon": asset.lon,
                    "props": asset.attrs,
                }
            )
    geo_layers = [layer for layer in layers_active if layer not in {"assets"}]
    if geo_layers:
        query = db.query(GeoFeature).filter(
            GeoFeature.case_id == case_id, GeoFeature.layer.in_(geo_layers)
        )
        if bbox:
            min_lon, min_lat, max_lon, max_lat = bbox
            query = query.filter(
                GeoFeature.lat >= min_lat,
                GeoFeature.lat <= max_lat,
                GeoFeature.lon >= min_lon,
                GeoFeature.lon <= max_lon,
            )
        for feature in query.limit(4000):
            out.append(
                {
                    "id": f"geo:{feature.layer}:{feature.ext_id}",
                    "layer": feature.layer,
                    "kind": "geo",
                    "value": feature.ext_id,
                    "label": feature.props.get("ip") or feature.ext_id,
                    "lat": feature.lat,
                    "lon": feature.lon,
                    "props": feature.props,
                }
            )
    return {"features": out, "count": len(out)}
