"""opencode session lifecycle helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from ..config import Config
from ..models import AppState, Case
from ..opencode_bridge import OpencodeError, session_view
from ..util import scope_summary


def case_title(case: Case) -> str:
    return f"caso-{case.slug}"


def directory_for(config: Config) -> str:
    configured = str(config.get("opencode.directory", "") or "")
    if configured:
        return str(Path(configured).expanduser())
    # The project root is the directory that owns Tarea.md; fall back to cwd.
    for candidate in (Path.cwd(), Path("/home/k3n0s/Prjkt")):
        if (candidate / "Tarea.md").exists():
            return str(candidate)
    return str(Path.cwd())


def case_brief(case: Case) -> str:
    assets = ", ".join(f"{a.kind}:{a.value}" for a in case.assets[:30]) or "ninguno"
    return (
        f"[Kenosys · brief de caso]\n"
        f"Caso: {case.name} (`{case.slug}`)\n"
        f"Modo: {case.mode}\n"
        f"Alcance: {scope_summary(case.scope or {})}\n"
        f"Activos conocidos: {assets}\n\n"
        "Trabaja solo dentro del alcance declarado. Prefiere fuentes pasivas antes que tocar el "
        "objetivo. No ejecutes herramientas de clase loud sin aprobación humana explícita. "
        "Toda afirmación debe anclarse a un activo y a evidencia verificable (comando, petición "
        "HTTP, fichero o captura) con su hash. Si falta contexto, pregunta antes de actuar. "
        "No borres rastros en el objetivo: no está en el alcance."
    )


async def ensure_case_session(request: Request, db: Session, case: Case) -> dict[str, Any]:
    client = request.app.state.opencode
    config: Config = request.app.state.config
    if not client.available:
        raise HTTPException(status_code=503, detail="opencode no está disponible")
    if case.opencode_session:
        existing = await client.get_session(case.opencode_session)
        if existing:
            return session_view(existing)
        case.opencode_session = None
        db.commit()
    title = case_title(case)
    try:
        found = await client.find_session(title)
        created = False
        if found:
            session = found
        else:
            session = await client.create_session(
                title=title,
                directory=directory_for(config),
                agent=str(config.get("opencode.agent", "K3n0s") or "K3n0s"),
                model=str(config.get("opencode.model", "") or "") or None,
            )
            created = True
        case.opencode_session = session["id"]
        db.commit()
        if created:
            try:
                await client.prompt(session["id"], case_brief(case), resume=False)
            except OpencodeError:
                pass
        return session_view(session)
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=f"opencode: {exc}") from exc


async def ensure_master_session(request: Request, db: Session) -> dict[str, Any]:
    client = request.app.state.opencode
    config: Config = request.app.state.config
    if not client.available:
        raise HTTPException(status_code=503, detail="opencode no está disponible")
    state = db.get(AppState, "master_session")
    if state and state.value.get("session_id"):
        existing = await client.get_session(state.value["session_id"])
        if existing:
            return session_view(existing)
    title = str(config.get("opencode.master_session", "Kenosys"))
    try:
        found = await client.find_session(title)
        created = False
        if found:
            session = found
        else:
            session = await client.create_session(
                title=title,
                directory=directory_for(config),
                agent=str(config.get("opencode.agent", "K3n0s") or "K3n0s"),
                model=str(config.get("opencode.model", "") or "") or None,
            )
            created = True
        if state is None:
            state = AppState(key="master_session", value={"session_id": session["id"]})
            db.add(state)
        else:
            state.value = {"session_id": session["id"]}
        db.commit()
        if created:
            try:
                await client.prompt(
                    session["id"],
                    "[Kenosys · sesión maestra]\n"
                    "Estás conectado a la consola de Kenosys. El operador puede verte desde la "
                    "web y desde el TUI de opencode. Mantén el contexto del caso activo, no "
                    "inventes evidencia y respeta el alcance y las reglas de ruido.",
                    resume=False,
                )
            except OpencodeError:
                pass
        return session_view(session)
    except OpencodeError as exc:
        raise HTTPException(status_code=503, detail=f"opencode: {exc}") from exc


def project_directory() -> str:
    return str(Path(os.environ.get("KENOSYS_PROJECT_DIR", Path.cwd())))
