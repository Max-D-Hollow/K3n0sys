"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from ..config import Config
from ..intercept.intruder import IntruderManager
from ..intercept.proxy import ProxyManager
from ..models import Case
from ..network import TorManager
from ..opencode_bridge import OpencodeClient
from ..runner.engine import Runner


def get_state(request: Request) -> Any:
    return request.app.state


def get_config(request: Request) -> Config:
    return request.app.state.config


def get_opencode(request: Request) -> OpencodeClient:
    return request.app.state.opencode


def get_tor(request: Request) -> TorManager:
    return request.app.state.tor


def get_runner(request: Request) -> Runner:
    return request.app.state.runner


def get_proxy(request: Request) -> ProxyManager:
    return request.app.state.proxy


def get_intruder(request: Request) -> IntruderManager:
    return request.app.state.intruder


def get_session_factory(request: Request) -> Any:
    return request.app.state.session_factory


def get_db(request: Request) -> Generator[Session, None, None]:
    session: Session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_case(db: Session, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Caso no encontrado")
    return case
