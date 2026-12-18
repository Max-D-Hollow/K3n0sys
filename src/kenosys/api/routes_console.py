"""Console: opencode session bridge, messages and the voice-friendly prompt API."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ..events import bus
from ..opencode_bridge import OpencodeError, normalize_messages, session_view
from ..schemas import PromptRequest
from .deps import get_case, get_db
from .session_helpers import ensure_case_session, ensure_master_session

router = APIRouter(prefix="/api", tags=["console"])


@router.get("/opencode/status")
async def opencode_status(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    client = request.app.state.opencode
    health = await client.health()
    sessions: list[dict[str, Any]] = []
    if health.get("ok"):
        try:
            sessions = [session_view(s) for s in await client.list_sessions(limit=20)]
        except OpencodeError:
            sessions = []
    return {"opencode": health, "sessions": sessions}


@router.get("/opencode/sessions")
async def opencode_sessions(request: Request) -> dict[str, Any]:
    client = request.app.state.opencode
    try:
        sessions = [session_view(s) for s in await client.list_sessions(limit=100)]
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"sessions": sessions}


@router.get("/opencode/agents")
async def opencode_agents(request: Request) -> dict[str, Any]:
    client = request.app.state.opencode
    try:
        agents = await client.agents()
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"agents": agents}


@router.get("/opencode/providers")
async def opencode_providers(request: Request) -> dict[str, Any]:
    client = request.app.state.opencode
    try:
        providers = await client.providers()
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"providers": providers}


@router.get("/opencode/models")
async def opencode_models(request: Request) -> dict[str, Any]:
    client = request.app.state.opencode
    try:
        models = await client.models()
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"models": models}


@router.get("/cases/{case_id}/console")
async def get_console(
    case_id: str,
    request: Request,
    session: Literal["case", "master"] = Query(default="case"),
    limit: int = Query(default=80, ge=1, le=300),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    if session == "master":
        meta = await ensure_master_session(request, db)
    else:
        meta = await ensure_case_session(request, db, case)
    client = request.app.state.opencode
    try:
        raw = await client.messages(meta["id"], limit=limit)
        messages = normalize_messages(raw)
        live = await client.get_session(meta["id"])
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=f"opencode: {exc}") from exc
    return {
        "session": session_view(live) if live else meta,
        "messages": messages,
        "busy": bool(live and session_view(live).get("busy")),
    }


@router.post("/cases/{case_id}/console")
async def send_console(
    case_id: str,
    payload: PromptRequest,
    request: Request,
    session: Literal["case", "master"] = Query(default="case"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    if session == "master":
        meta = await ensure_master_session(request, db)
    else:
        meta = await ensure_case_session(request, db, case)
    client = request.app.state.opencode
    try:
        result = await client.prompt(meta["id"], payload.text)
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=f"opencode: {exc}") from exc
    bus.publish(
        "console.prompt",
        {"case_id": case_id, "session_id": meta["id"], "text": payload.text[:2000]},
    )
    return {"ok": True, "session_id": meta["id"], "result": result}


@router.post("/cases/{case_id}/console/interrupt")
async def interrupt_console(
    case_id: str,
    request: Request,
    session: Literal["case", "master"] = Query(default="case"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    meta = await (ensure_master_session(request, db) if session == "master" else ensure_case_session(request, db, case))
    try:
        result = await request.app.state.opencode.interrupt(meta["id"])
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    bus.publish("console.interrupt", {"case_id": case_id, "session_id": meta["id"]})
    return {"ok": True, "result": result}
