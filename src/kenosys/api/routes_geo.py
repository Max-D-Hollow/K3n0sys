"""Globe data: layers, features, passive resolution."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..collectors.geo import features as collect_features
from ..collectors.geo import layers as collect_layers
from ..collectors.geo import resolve_target
from ..schemas import GeoResolveRequest
from .deps import get_case, get_config, get_db, get_tor

router = APIRouter(prefix="/api", tags=["globe"])


@router.get("/geo/layers")
def geo_layers(case_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_case(db, case_id)
    return {"layers": collect_layers(db, case_id)}


@router.get("/geo/features")
def geo_features(
    case_id: str,
    layers: str = Query(default="assets,infra,exposure"),
    bbox: str | None = Query(default=None, description="minLon,minLat,maxLon,maxLat"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_case(db, case_id)
    active = {layer.strip() for layer in layers.split(",") if layer.strip()}
    box = None
    if bbox:
        try:
            box = tuple(float(part) for part in bbox.split(","))  # type: ignore[assignment]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="bbox inválido") from exc
        if len(box) != 4:
            raise HTTPException(status_code=400, detail="bbox debe tener 4 valores")
    return collect_features(db, case_id, box, active)


@router.post("/cases/{case_id}/geo/resolve")
async def resolve_geo(
    case_id: str,
    payload: GeoResolveRequest,
    db: Session = Depends(get_db),
    config=Depends(get_config),
    tor=Depends(get_tor),
) -> dict[str, Any]:
    case = get_case(db, case_id)
    try:
        result = await resolve_target(db, case, payload, config, tor)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Colector: {exc}") from exc
    return result
