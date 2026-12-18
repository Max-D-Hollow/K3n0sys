"""Interceptor: history, repeater, intruder, proxy and CA."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..events import bus
from ..intercept.http import flow_view, send_http
from ..intercept.intruder import _plan_hash, validate_plan
from ..models import Case, Flow, IntruderRun
from ..schemas import IntruderPlanRequest, IntruderRunRequest, ProxyStartRequest, RepeaterRequest
from ..util import sha256_text
from ..views import flow_summary, intruder_view
from .deps import get_case, get_config, get_db, get_intruder, get_proxy, get_tor

router = APIRouter(prefix="/api", tags=["interceptor"])


# --------------------------------------------------------------------- history
@router.get("/cases/{case_id}/flows")
def list_flows(
    case_id: str,
    method: str | None = None,
    status: int | None = None,
    host: str | None = None,
    q: str | None = None,
    limit: int = Query(default=80, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_case(db, case_id)
    filters = [Flow.case_id == case_id]
    if method:
        filters.append(func.upper(Flow.method) == method.upper())
    if status is not None:
        filters.append(Flow.status == status)
    if host:
        filters.append(Flow.upstream_host.ilike(f"%{host}%"))
    if q:
        needle = f"%{q}%"
        filters.append(or_(Flow.url.ilike(needle), Flow.res_body.ilike(needle)))
    total = db.scalar(select(func.count()).select_from(Flow).where(*filters)) or 0
    rows = db.scalars(
        select(Flow).where(*filters).order_by(Flow.captured_at.desc()).offset(offset).limit(limit)
    ).all()
    return {"flows": [flow_summary(row) for row in rows], "total": total, "offset": offset, "limit": limit}


@router.get("/flows/{flow_id}")
def get_flow(flow_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(Flow, flow_id)
    if not row:
        raise HTTPException(status_code=404, detail="Flujo no encontrado")
    return {"flow": flow_view(row)}


# -------------------------------------------------------------------- repeater
@router.post("/cases/{case_id}/repeater")
async def repeater(
    case_id: str,
    payload: RepeaterRequest,
    db: Session = Depends(get_db),
    config=Depends(get_config),
    tor=Depends(get_tor),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    try:
        flow = await send_http(db, case, payload, config, tor, tags=["repeater"])
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    bus.publish("flow.captured", {"flow": flow_summary(flow), "case_id": case.id})
    return {"flow": flow_view(flow)}


# --------------------------------------------------------------------- intruder
@router.post("/cases/{case_id}/intruder/plan")
def intruder_plan(
    case_id: str,
    payload: IntruderPlanRequest,
    db: Session = Depends(get_db),
    config=Depends(get_config),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    try:
        plan = validate_plan(db, case, payload, config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "plan": plan,
        "plan_sha256": plan["plan_sha256"],
        "summary": {
            "requests": plan["total_requests"],
            "estimated_seconds": plan["estimated_seconds"],
            "positions": len(plan["positions"]),
            "payloads": plan["payloads"]["count"],
            "route": plan["route"],
            "warnings": plan["warnings"],
        },
    }


@router.post("/cases/{case_id}/intruder/run", status_code=202)
async def intruder_run(
    case_id: str,
    payload: IntruderRunRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    plan = payload.plan or {}
    if str(plan.get("case_id")) != case.id:
        raise HTTPException(status_code=400, detail="El plan pertenece a otro caso")
    if _plan_hash(plan) != payload.plan_sha256:
        raise HTTPException(status_code=409, detail="El plan cambió después de validarlo: vuelve a validar")
    if not payload.approved:
        raise HTTPException(status_code=403, detail="El intruder exige aprobación humana explícita")
    run = IntruderRun(
        case_id=case.id,
        flow_id=plan.get("flow_id"),
        plan=plan,
        plan_sha256=payload.plan_sha256,
        approved_by=payload.approved_by,
        status="queued",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    bus.publish("intruder.queued", {"run_id": run.id, "total": plan.get("total_requests")})
    await request.app.state.intruder.start(run.id, request.app.state.session_factory)
    return {"run": intruder_view(run)}


@router.get("/cases/{case_id}/intruders")
def list_intruders(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    rows = db.scalars(
        select(IntruderRun)
        .where(IntruderRun.case_id == case_id)
        .order_by(IntruderRun.created_at.desc())
        .limit(40)
    ).all()
    return {"runs": [intruder_view(row, include_plan=False) for row in rows]}


@router.get("/intruder/{run_id}")
def get_intruder(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = db.get(IntruderRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Campaña no encontrada")
    flows = db.scalars(
        select(Flow)
        .where(Flow.intruder_run_id == run_id)
        .order_by(Flow.captured_at.desc())
        .limit(60)
    ).all()
    return {"run": intruder_view(run), "flows": [flow_summary(row) for row in flows]}


@router.post("/intruder/{run_id}/stop")
def stop_intruder(run_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = db.get(IntruderRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Campaña no encontrada")
    request.app.state.intruder.stop(run_id)
    return {"stopping": True, "run_id": run_id}


# ------------------------------------------------------------------------ proxy
@router.get("/proxy/status")
def proxy_status(request: Request) -> dict[str, Any]:
    proxy = request.app.state.proxy
    status = proxy.status()
    status["ca_url"] = "/ca"
    status["listen"] = f"{proxy.host}:{proxy.port}"
    return {"proxy": status}


@router.post("/proxy/start")
async def proxy_start(
    payload: ProxyStartRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, payload.case_id)
    try:
        status = await request.app.state.proxy.start(case.id, payload.mode, payload.case_scope)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    bus.publish("proxy.started", {"case_id": case.id, "mode": payload.mode})
    return {"proxy": {**status, "ca_url": "/ca"}}


@router.post("/proxy/stop")
async def proxy_stop(request: Request) -> dict[str, Any]:
    await request.app.state.proxy.stop()
    bus.publish("proxy.stopped", {})
    return {"proxy": {**request.app.state.proxy.status(), "ca_url": "/ca"}}


@router.get("/ca")
def ca_certificate(request: Request) -> FileResponse:
    path = request.app.state.proxy.ca_path
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="El CA aún no existe: arranca el proxy una vez para generarlo",
        )
    return FileResponse(
        path,
        media_type="application/x-x509-ca-cert",
        filename="kenosys-mitmproxy-ca.pem",
    )


# --------------------------------------------------------- internal addon intake
@router.post("/internal/flows", status_code=201)
def internal_flow(payload: dict[str, Any], db: Session = Depends(get_db)) -> dict[str, Any]:
    case_id = str(payload.get("case_id") or "")
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Caso desconocido")
    captured = payload.get("captured_at")
    try:
        at = datetime.fromisoformat(str(captured).replace("Z", "+00:00")) if captured else datetime.now(UTC)
    except ValueError:
        at = datetime.now(UTC)
    req_body = payload.get("req_body")
    res_body = payload.get("res_body")
    row = Flow(
        case_id=case.id,
        upstream_host=str(payload.get("upstream_host") or "unknown")[:255],
        scheme=str(payload.get("scheme") or "https")[:12],
        method=str(payload.get("method") or "GET")[:12],
        url=str(payload.get("url") or "")[:8000],
        req_headers=payload.get("req_headers") or {},
        req_body=req_body,
        req_sha256=sha256_text(req_body),
        status=payload.get("status"),
        res_headers=payload.get("res_headers") or {},
        res_body=res_body,
        res_sha256=sha256_text(res_body),
        size=len(res_body.encode()) if isinstance(res_body, str) else 0,
        duration_ms=int(payload.get("duration_ms") or 0),
        tags=list(payload.get("tags") or ["proxy"]),
        captured_at=at,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    bus.publish("flow.captured", {"flow": flow_summary(row), "case_id": case.id})
    return {"flow_id": row.id}
