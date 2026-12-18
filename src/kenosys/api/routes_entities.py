"""Assets, findings, evidence and the Blackboard."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..events import bus
from ..models import Asset, Board, Evidence, Finding, Flow
from ..schemas import AssetCreate, AssetUpdate, BoardUpdate, EvidenceCreate, FindingCreate, FindingUpdate
from ..util import audit, sha256_text
from ..views import asset_view, board_view, evidence_view, finding_view
from .deps import get_case, get_db

router = APIRouter(prefix="/api", tags=["entities"])


def _find(db: Session, model: Any, row_id: str) -> Any:
    row = db.get(model, row_id)
    if not row:
        raise HTTPException(status_code=404, detail="Recurso no encontrado")
    return row


# --------------------------------------------------------------------- assets
@router.get("/cases/{case_id}/assets")
def list_assets(case_id: str, kind: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    query = select(Asset).where(Asset.case_id == case_id)
    if kind:
        query = query.where(Asset.kind == kind)
    rows = db.scalars(query.order_by(Asset.first_seen.desc())).all()
    return {"assets": [asset_view(row) for row in rows]}


@router.post("/cases/{case_id}/assets", status_code=201)
def create_asset(case_id: str, payload: AssetCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    existing = db.scalar(
        select(Asset).where(Asset.case_id == case_id, Asset.kind == payload.kind, Asset.value == payload.value)
    )
    if existing:
        existing.label = payload.label if payload.label is not None else existing.label
        existing.lat = payload.lat if payload.lat is not None else existing.lat
        existing.lon = payload.lon if payload.lon is not None else existing.lon
        if payload.attrs:
            existing.attrs = {**(existing.attrs or {}), **payload.attrs}
        audit(db, "asset.updated", resource=f"case:{case.id}", detail={"asset": existing.id})
        db.commit()
        db.refresh(existing)
        bus.publish("asset.updated", {"asset": asset_view(existing)})
        return {"asset": asset_view(existing), "created": False}
    asset = Asset(
        case_id=case.id,
        kind=payload.kind,
        value=payload.value.strip(),
        label=payload.label,
        lat=payload.lat,
        lon=payload.lon,
        attrs=payload.attrs,
    )
    db.add(asset)
    audit(db, "asset.created", resource=f"case:{case.id}", detail={"kind": payload.kind, "value": payload.value})
    db.commit()
    db.refresh(asset)
    bus.publish("asset.created", {"asset": asset_view(asset)})
    return {"asset": asset_view(asset), "created": True}


@router.patch("/assets/{asset_id}")
def update_asset(asset_id: str, payload: AssetUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    asset = _find(db, Asset, asset_id)
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(asset, key, value)
    audit(db, "asset.updated", resource=f"asset:{asset.id}", detail={"fields": list(changes)})
    db.commit()
    db.refresh(asset)
    bus.publish("asset.updated", {"asset": asset_view(asset)})
    return {"asset": asset_view(asset)}


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    asset = _find(db, Asset, asset_id)
    audit(db, "asset.deleted", resource=f"asset:{asset_id}", detail={"value": asset.value})
    db.delete(asset)
    db.commit()
    bus.publish("asset.deleted", {"asset_id": asset_id})
    return {"deleted": True}


# ------------------------------------------------------------------- findings
@router.get("/cases/{case_id}/findings")
def list_findings(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    rows = db.scalars(
        select(Finding).where(Finding.case_id == case_id).order_by(Finding.created_at.desc())
    ).all()
    return {"findings": [finding_view(row, with_evidence=True) for row in rows]}


@router.post("/cases/{case_id}/findings", status_code=201)
def create_finding(case_id: str, payload: FindingCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    finding = Finding(
        case_id=case.id,
        title=payload.title.strip(),
        severity=payload.severity,
        klass=payload.klass,
        confidence=payload.confidence,
        status=payload.status,
        body=payload.body,
    )
    if payload.asset_ids:
        assets = db.scalars(
            select(Asset).where(Asset.case_id == case_id, Asset.id.in_(payload.asset_ids))
        ).all()
        finding.assets = list(assets)
    db.add(finding)
    audit(db, "finding.created", resource=f"case:{case.id}", detail={"title": finding.title})
    db.commit()
    db.refresh(finding)
    bus.publish("finding.created", {"finding": finding_view(finding)})
    return {"finding": finding_view(finding, with_evidence=True)}


@router.get("/findings/{finding_id}")
def get_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    finding = _find(db, Finding, finding_id)
    return {"finding": finding_view(finding, with_evidence=True)}


@router.patch("/findings/{finding_id}")
def update_finding(finding_id: str, payload: FindingUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    finding = _find(db, Finding, finding_id)
    changes = payload.model_dump(exclude_unset=True)
    asset_ids = changes.pop("asset_ids", None)
    for key, value in changes.items():
        setattr(finding, key, value)
    if asset_ids is not None:
        assets = db.scalars(
            select(Asset).where(Asset.case_id == finding.case_id, Asset.id.in_(asset_ids))
        ).all()
        finding.assets = list(assets)
    audit(db, "finding.updated", resource=f"finding:{finding.id}", detail={"fields": list(changes)})
    db.commit()
    db.refresh(finding)
    bus.publish("finding.updated", {"finding": finding_view(finding)})
    return {"finding": finding_view(finding, with_evidence=True)}


@router.delete("/findings/{finding_id}")
def delete_finding(finding_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    finding = _find(db, Finding, finding_id)
    audit(db, "finding.deleted", resource=f"finding:{finding_id}", detail={"title": finding.title})
    db.delete(finding)
    db.commit()
    bus.publish("finding.deleted", {"finding_id": finding_id})
    return {"deleted": True}


# ------------------------------------------------------------------- evidence
def _evidence_path(config: Any, evidence_id: str, kind: str) -> Path:
    ext = {"http": "json", "command": "txt", "file": "bin", "screenshot": "png", "source": "txt", "note": "md"}.get(
        kind, "txt"
    )
    return config.evidence_dir / f"{evidence_id}.{ext}"


@router.get("/cases/{case_id}/evidence")
def list_evidence(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    rows = db.scalars(
        select(Evidence).where(Evidence.case_id == case_id).order_by(Evidence.captured_at.desc())
    ).all()
    return {"evidence": [evidence_view(row) for row in rows]}


@router.post("/cases/{case_id}/evidence", status_code=201)
def create_evidence(case_id: str, payload: EvidenceCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    evidence = Evidence(
        case_id=case.id,
        finding_id=payload.finding_id,
        kind=payload.kind,
        source=payload.source,
        body=payload.body,
        attrs=payload.attrs,
    )
    if payload.finding_id:
        finding = db.get(Finding, payload.finding_id)
        if not finding or finding.case_id != case_id:
            raise HTTPException(status_code=400, detail="El hallazgo no pertenece al caso")
    db.add(evidence)
    db.flush()
    if payload.body is not None:
        path = _evidence_path_db(db, evidence.id, payload.kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload.body, encoding="utf-8")
        os.chmod(path, 0o600)
        evidence.path = str(path)
        evidence.sha256 = sha256_text(payload.body)
        evidence.attrs = {**(evidence.attrs or {}), "size": len(payload.body.encode())}
    audit(db, "evidence.created", resource=f"case:{case.id}", detail={"kind": payload.kind, "sha256": evidence.sha256})
    db.commit()
    db.refresh(evidence)
    bus.publish("evidence.created", {"evidence": evidence_view(evidence)})
    return {"evidence": evidence_view(evidence)}


def _evidence_path_db(db: Session, evidence_id: str, kind: str) -> Path:
    # The app state config is not available in a plain dependency here; store
    # evidence beside the configured data dir resolved from the DB's process.
    from ..config import load_config

    return _evidence_path(load_config(), evidence_id, kind)


@router.get("/evidence/{evidence_id}")
def get_evidence(evidence_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    evidence = _find(db, Evidence, evidence_id)
    return {"evidence": evidence_view(evidence)}


@router.get("/evidence/{evidence_id}/download")
def download_evidence(evidence_id: str, db: Session = Depends(get_db)) -> FileResponse:
    evidence = _find(db, Evidence, evidence_id)
    if not evidence.path or not Path(evidence.path).exists():
        raise HTTPException(status_code=404, detail="La evidencia no tiene fichero")
    return FileResponse(evidence.path, filename=Path(evidence.path).name)


@router.delete("/evidence/{evidence_id}")
def delete_evidence(evidence_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    evidence = _find(db, Evidence, evidence_id)
    if evidence.path:
        Path(evidence.path).unlink(missing_ok=True)
    audit(db, "evidence.deleted", resource=f"evidence:{evidence_id}", detail={"kind": evidence.kind})
    db.delete(evidence)
    db.commit()
    bus.publish("evidence.deleted", {"evidence_id": evidence_id})
    return {"deleted": True}


@router.post("/cases/{case_id}/flows/{flow_id}/evidence", status_code=201)
def flow_to_evidence(case_id: str, flow_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    flow = db.get(Flow, flow_id)
    if not flow or flow.case_id != case_id:
        raise HTTPException(status_code=404, detail="Flujo no encontrado en el caso")
    body = json.dumps(
        {
            "request": {
                "method": flow.method,
                "url": flow.url,
                "headers": flow.req_headers,
                "body": flow.req_body,
                "sha256": flow.req_sha256,
            },
            "response": {
                "status": flow.status,
                "headers": flow.res_headers,
                "body": flow.res_body,
                "sha256": flow.res_sha256,
            },
            "flow_id": flow.id,
            "captured_at": flow.captured_at.isoformat() if flow.captured_at else None,
        },
        indent=2,
        ensure_ascii=False,
    )
    evidence = Evidence(
        case_id=case.id,
        kind="http",
        source=flow.url,
        body=body,
        sha256=sha256_text(body),
        attrs={"flow_id": flow.id, "method": flow.method, "status": flow.status},
    )
    db.add(evidence)
    db.flush()
    path = _evidence_path_db(db, evidence.id, "http")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    os.chmod(path, 0o600)
    evidence.path = str(path)
    audit(db, "evidence.from_flow", resource=f"case:{case.id}", detail={"flow_id": flow.id})
    db.commit()
    db.refresh(evidence)
    bus.publish("evidence.created", {"evidence": evidence_view(evidence)})
    return {"evidence": evidence_view(evidence)}


# ---------------------------------------------------------------------- board
def _empty_board() -> dict[str, Any]:
    return {"cards": [], "links": [], "viewport": {"x": 0, "y": 0, "zoom": 1}}


def _get_board(db: Session, case_id: str) -> Board:
    board = db.get(Board, case_id)
    if not board:
        board = Board(case_id=case_id, data=_empty_board())
        db.add(board)
        db.commit()
        db.refresh(board)
    return board


@router.get("/cases/{case_id}/board")
def get_board(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    return board_view(_get_board(db, case_id))


@router.put("/cases/{case_id}/board")
def put_board(case_id: str, payload: BoardUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    data = payload.data or {}
    if not isinstance(data.get("cards", []), list) or not isinstance(data.get("links", []), list):
        raise HTTPException(status_code=400, detail="Formato de blackboard inválido")
    board = _get_board(db, case_id)
    board.data = data
    audit(db, "board.updated", resource=f"case:{case_id}", detail={"cards": len(data.get("cards", []))})
    db.commit()
    db.refresh(board)
    bus.publish("board.updated", {"case_id": case_id, "cards": len(data.get("cards", []))})
    return board_view(board)


@router.post("/cases/{case_id}/board/cards", status_code=201)
def add_board_card(case_id: str, payload: dict[str, Any], db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    board = _get_board(db, case_id)
    data = dict(board.data or _empty_board())
    cards = list(data.get("cards", []))
    card = dict(payload)
    card.setdefault("id", f"card-{uuid.uuid4().hex[:10]}")
    card.setdefault("title", "Tarjeta")
    card.setdefault("body", "")
    card.setdefault("kind", "note")
    card.setdefault("x", 80 + (len(cards) % 6) * 40)
    card.setdefault("y", 80 + (len(cards) % 6) * 30)
    card.setdefault("w", 280)
    card.setdefault("h", 160)
    cards.append(card)
    data["cards"] = cards
    board.data = data
    db.commit()
    db.refresh(board)
    bus.publish("board.updated", {"case_id": case_id, "cards": len(cards)})
    return {"card": card, "board": board_view(board)}


@router.delete("/cases/{case_id}/board/cards/{card_id}")
def delete_board_card(case_id: str, card_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    board = _get_board(db, case_id)
    data = dict(board.data or _empty_board())
    data["cards"] = [c for c in data.get("cards", []) if c.get("id") != card_id]
    data["links"] = [
        link for link in data.get("links", []) if link.get("from") != card_id and link.get("to") != card_id
    ]
    board.data = data
    db.commit()
    db.refresh(board)
    return board_view(board)


@router.get("/cases/{case_id}/board.md", response_class=PlainTextResponse)
def board_markdown(case_id: str, db: Session = Depends(get_db)) -> PlainTextResponse:
    board = _get_board(db, case_id)
    data = board.data or {}
    lines = [f"# Blackboard · {case_id}", ""]
    for card in data.get("cards", []):
        lines.append(f"## {card.get('title', 'Tarjeta')}")
        lines.append("")
        lines.append(card.get("body", ""))
        lines.append("")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown; charset=utf-8")
