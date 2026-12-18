"""Runner: preview, execution and cancellation under the case policy."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Case, Exploration
from ..runner.engine import exploration_view
from ..schemas import RunRequest
from .deps import get_case, get_db, get_runner

router = APIRouter(prefix="/api", tags=["runner"])


@router.get("/cases/{case_id}/runs")
def list_runs(
    case_id: str,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_case(db, case_id)
    rows = db.scalars(
        select(Exploration)
        .where(Exploration.case_id == case_id)
        .order_by(Exploration.started_at.desc())
        .limit(max(1, min(limit, 200)))
    ).all()
    return {"runs": [exploration_view(row) for row in rows]}


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(Exploration, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Ejecución no encontrada")
    return {"run": exploration_view(row)}


@router.post("/cases/{case_id}/run/preview")
def preview_run(
    case_id: str,
    payload: RunRequest,
    request: Request,
    db: Session = Depends(get_db),
    runner=Depends(get_runner),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    decision = runner.preview(
        case, payload.tool, payload.args, payload.intent, payload.acknowledge_direct
    )
    return {"decision": decision.as_dict()}


@router.post("/cases/{case_id}/run", status_code=202)
async def start_run(
    case_id: str,
    payload: RunRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    runner = request.app.state.runner
    session_factory = request.app.state.session_factory
    case_id = case.id

    async def job() -> None:
        worker: Session = session_factory()
        try:
            fresh = worker.get(Case, case_id)
            if fresh is None:
                return
            await runner.execute(
                worker,
                fresh,
                payload.tool,
                payload.args,
                payload.intent,
                payload.acknowledge_direct,
            )
        finally:
            worker.close()

    asyncio.create_task(job(), name=f"kenosys-run-{case.id[:8]}")
    return {
        "started": True,
        "case_id": case.id,
        "tool": payload.tool,
        "detail": "La ejecución se evalúa en servidor; sigue el evento run.updated.",
    }


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: int, request: Request) -> dict[str, Any]:
    ok = await request.app.state.runner.cancel(run_id)
    return {"cancelled": ok, "run_id": run_id}
