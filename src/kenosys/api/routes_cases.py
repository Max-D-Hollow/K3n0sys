"""Cases, the case graph and the report."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..events import bus
from ..models import Asset, Board, Case, Evidence, Finding, Flow, IntruderRun
from ..report import render_report
from ..schemas import CaseCreate, CaseUpdate, Scope
from ..util import audit, slugify
from ..views import case_view, flow_summary
from .deps import get_case, get_db
from .session_helpers import ensure_case_session

log = logging.getLogger("kenosys.cases")
router = APIRouter(prefix="/api", tags=["cases"])


def case_counts(db: Session, case_id: str) -> dict[str, int]:
    return {
        "assets": db.scalar(select(func.count()).select_from(Asset).where(Asset.case_id == case_id)) or 0,
        "findings": db.scalar(select(func.count()).select_from(Finding).where(Finding.case_id == case_id)) or 0,
        "evidence": db.scalar(select(func.count()).select_from(Evidence).where(Evidence.case_id == case_id)) or 0,
        "flows": db.scalar(select(func.count()).select_from(Flow).where(Flow.case_id == case_id)) or 0,
        "intruder_runs": db.scalar(select(func.count()).select_from(IntruderRun).where(IntruderRun.case_id == case_id)) or 0,
    }


async def _bootstrap_session(app: Any, case_id: str) -> None:
    db: Session = app.state.session_factory()
    try:
        case = db.get(Case, case_id)
        if not case:
            return
        request = SimpleNamespace(app=app)
        session = await ensure_case_session(request, db, case)
        bus.publish("case.session", {"case_id": case_id, "session": session})
    except Exception as exc:
        log.warning("No se pudo crear la sesión del caso %s: %s", case_id, exc)
        bus.publish("case.session.failed", {"case_id": case_id, "detail": str(exc)})
    finally:
        db.close()


@router.get("/cases")
def list_cases(db: Session = Depends(get_db)) -> dict[str, Any]:
    cases = db.scalars(select(Case).order_by(Case.updated_at.desc())).all()
    return {"cases": [case_view(case, case_counts(db, case.id)) for case in cases]}


@router.post("/cases", status_code=201)
async def create_case(payload: CaseCreate, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    base_slug = slugify(payload.name)
    slug = base_slug
    n = 2
    while db.scalar(select(Case.id).where(Case.slug == slug)):
        slug = f"{base_slug}-{n}"
        n += 1
    scope = payload.scope.model_dump()
    if payload.mode == "lab" and not (scope["domains"] or scope["ips"] or scope["urls"]):
        scope["ips"] = ["127.0.0.1"]
    case = Case(
        name=payload.name.strip(),
        slug=slug,
        mode=payload.mode,
        scope=scope,
        notes=payload.notes,
    )
    db.add(case)
    db.flush()
    db.add(
        Board(
            case_id=case.id,
            data={"cards": [], "links": [], "viewport": {"x": 0, "y": 0, "zoom": 1}},
        )
    )
    audit(db, "case.created", resource=f"case:{case.id}", detail={"name": case.name, "mode": case.mode})
    db.commit()
    db.refresh(case)
    asyncio.create_task(_bootstrap_session(request.app, case.id))
    bus.publish("case.created", {"case": case_view(case, case_counts(db, case.id))})
    return {"case": case_view(case, case_counts(db, case.id))}


@router.get("/cases/{case_id}")
def get_case_detail(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    return {"case": case_view(case, case_counts(db, case_id))}


@router.patch("/cases/{case_id}")
def update_case(case_id: str, payload: CaseUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    changes = payload.model_dump(exclude_unset=True)
    if "scope" in changes and changes["scope"] is not None:
        changes["scope"] = Scope(**changes["scope"]).model_dump()
    for key, value in changes.items():
        setattr(case, key, value)
    audit(db, "case.updated", resource=f"case:{case.id}", detail={"fields": list(changes)})
    db.commit()
    db.refresh(case)
    bus.publish("case.updated", {"case": case_view(case, case_counts(db, case_id))})
    return {"case": case_view(case, case_counts(db, case_id))}


@router.get("/cases/{case_id}/delete-preview")
def delete_preview(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    evidence = db.scalars(select(Evidence).where(Evidence.case_id == case_id)).all()
    return {
        "case": case_view(case, case_counts(db, case_id)),
        "opencode_session": case.opencode_session,
        "evidence_files": [e.path for e in evidence if e.path],
        "warning": "El borrado elimina el caso, su grafo, su tráfico y su evidencia. La sesión de opencode se elimina también.",
    }


@router.delete("/cases/{case_id}")
async def delete_case(
    case_id: str,
    request: Request,
    confirm: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    if not confirm:
        raise HTTPException(status_code=400, detail="Borrado no confirmado: añade ?confirm=true tras revisar la vista previa")
    session_id = case.opencode_session
    evidence_paths = [e.path for e in db.scalars(select(Evidence).where(Evidence.case_id == case_id)).all() if e.path]
    audit(db, "case.deleted", resource=f"case:{case_id}", detail={"name": case.name, "session": session_id})
    db.delete(case)
    db.commit()
    for path in evidence_paths:
        try:
            from pathlib import Path

            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
    if session_id:
        asyncio.create_task(request.app.state.opencode.delete_session(session_id))
    bus.publish("case.deleted", {"case_id": case_id})
    return {"deleted": True, "case_id": case_id}


@router.get("/cases/{case_id}/summary")
def case_summary(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    case = get_case(db, case_id)
    findings = db.scalars(select(Finding).where(Finding.case_id == case_id)).all()
    severity: dict[str, int] = {}
    for finding in findings:
        key = (finding.severity or "info").lower()
        severity[key] = severity.get(key, 0) + 1
    recent = db.scalars(
        select(Flow).where(Flow.case_id == case_id).order_by(Flow.captured_at.desc()).limit(8)
    ).all()
    return {
        "case": case_view(case, case_counts(db, case_id)),
        "severity": severity,
        "recent_flows": [flow_summary(flow) for flow in recent],
    }


@router.get("/cases/{case_id}/report.md", response_class=PlainTextResponse)
def case_report(case_id: str, db: Session = Depends(get_db)) -> PlainTextResponse:
    case = get_case(db, case_id)
    text = render_report(db, case)
    return PlainTextResponse(
        text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{case.slug}-report.md"'},
    )
