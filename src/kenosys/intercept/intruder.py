"""Intruder plan validation and guarded execution.

The AI may propose a plan, but the server validates the schema, scope, payload
size and budget. A human approves the exact plan hash; the executor stops on
lockout, 429 bursts, identical responses or budget exhaustion.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.orm import Session, sessionmaker

from ..config import Config
from ..events import EventBus
from ..models import Case, Flow, IntruderRun
from ..network import TorManager
from ..schemas import IntruderPlanRequest, Position, RepeaterRequest
from ..util import audit, sha256_text
from .http import send_http, validate_target

LOCKOUT_WORDS = (
    "lockout",
    "locked out",
    "too many attempts",
    "too many requests",
    "captcha",
    "rate limit",
    "blocked",
    "try again later",
)
SUPPORTED_STOPS = {"lockout", "status_429_burst", "identical_3", "max_requests", "time_budget"}


class PlanError(ValueError):
    pass


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _plan_hash(plan: dict[str, Any]) -> str:
    clean = {k: v for k, v in plan.items() if k != "plan_sha256"}
    return hashlib.sha256(_canonical(clean).encode()).hexdigest()


def _allowed_payload_path(config: Config, path: str) -> Path:
    candidate = Path(path).expanduser().resolve()
    roots = [
        (config.data_dir / "wordlists").resolve(),
        Path("/usr/share/wordlists").resolve(),
        Path("/usr/share/seclists").resolve(),
    ]
    if not any(candidate == root or root in candidate.parents for root in roots):
        raise PlanError(
            "La ruta de payloads debe estar dentro de "
            "~/.local/share/kenosys/wordlists, /usr/share/wordlists o /usr/share/seclists"
        )
    if not candidate.is_file():
        raise PlanError(f"No existe el fichero de payloads: {candidate}")
    return candidate


def _load_payloads(config: Config, req: IntruderPlanRequest, max_items: int) -> tuple[list[str], dict[str, Any]]:
    meta: dict[str, Any] = {"kind": req.payloads.kind}
    if req.payloads.kind == "list":
        values = [str(v).strip() for v in req.payloads.values if str(v).strip()]
        meta["source"] = "list"
    else:
        if not req.payloads.path:
            raise PlanError("payloads.path es obligatorio para kind=file")
        path = _allowed_payload_path(config, req.payloads.path)
        values = []
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                values.append(line)
                if len(values) >= max_items:
                    break
        meta["source"] = str(path)
        meta["source_sha256"] = sha256_text(path.read_bytes())
    if not values:
        raise PlanError("No hay payloads que ejecutar")
    if len(values) > max_items:
        values = values[:max_items]
    meta["count"] = len(values)
    return values, meta


def _base_from_flow(flow: Flow, req: IntruderPlanRequest) -> RepeaterRequest:
    return RepeaterRequest(
        method=flow.method,
        url=flow.url,
        headers=dict(flow.req_headers or {}),
        body=flow.req_body,
        route=req.base.route if req.base else "auto",
        acknowledge_direct=req.base.acknowledge_direct if req.base else False,
        tls_verify=req.base.tls_verify if req.base else True,
        follow_redirects=req.base.follow_redirects if req.base else False,
    )


def validate_plan(
    db: Session,
    case: Case,
    req: IntruderPlanRequest,
    config: Config,
) -> dict[str, Any]:
    base = req.base
    flow = None
    if req.flow_id is not None:
        flow = db.get(Flow, req.flow_id)
        if not flow or flow.case_id != case.id:
            raise PlanError("El flujo base no existe en este caso")
        if base is None:
            base = _base_from_flow(flow, req)
    if base is None:
        raise PlanError("Indica flow_id o base")
    if len(base.url) > 4096:
        raise PlanError("URL demasiado larga")
    route, warning = validate_target(
        case, config, base.url, base.route, base.acknowledge_direct
    )
    warnings: list[str] = [warning] if warning else []

    max_config = int(config.get("interceptor.intruder.max_requests", 100))
    hard_max = min(500, max(1, max_config))
    max_requests = min(req.max_requests, hard_max)
    if max_requests < req.max_requests:
        warnings.append(f"max_requests recortado a {max_requests} por configuración")

    per_position = max(1, max_requests // max(1, len(req.positions)))
    if req.payloads.kind == "list" and len(req.payloads.values) > per_position:
        warnings.append(f"payloads recortados a {per_position} por posición")
    values, payload_meta = _load_payloads(config, req, per_position)

    total = len(req.positions) * len(values)
    if total > max_requests:
        total = max_requests
        warnings.append(f"Total recortado a {max_requests} peticiones")

    body = base.body or ""
    for position in req.positions:
        if position.in_ == "body_json":
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError as exc:
                raise PlanError(f"body_json: el cuerpo base no es JSON ({exc})") from exc
            if not isinstance(parsed, dict):
                raise PlanError("body_json: el cuerpo base debe ser un objeto JSON")
        elif position.in_ == "body_form":
            if not body:
                raise PlanError("body_form: el cuerpo base está vacío")
        elif position.in_ == "body_raw":
            if "§" not in body and "{{payload}}" not in body:
                raise PlanError("body_raw: marca la posición con § o {{payload}}")
        elif position.in_ in {"header", "url"} and not position.name:
            raise PlanError(f"{position.in_}: falta el nombre de la posición")

    delay = max(0, req.delay_ms)
    jitter = max(0, req.jitter_ms)
    estimated = round(total * (delay + jitter / 2) / 1000, 1)
    plan = {
        "case_id": case.id,
        "flow_id": req.flow_id,
        "base": base.model_dump(),
        "positions": [p.model_dump(by_alias=True) for p in req.positions],
        "payloads": {
            **payload_meta,
            "values": values,
        },
        "attack": req.attack,
        "concurrency": 1,
        "delay_ms": delay,
        "jitter_ms": jitter,
        "max_requests": max_requests,
        "stop_on": [s for s in req.stop_on if s in SUPPORTED_STOPS] or list(SUPPORTED_STOPS),
        "route": route,
        "total_requests": total,
        "estimated_seconds": estimated,
        "warnings": warnings,
    }
    plan["plan_sha256"] = _plan_hash(plan)
    return plan


def _set_dotted(obj: dict[str, Any], name: str, value: Any) -> None:
    parts = name.split(".")
    node = obj
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise PlanError(f"Ruta JSON inválida: {name}")
    node[parts[-1]] = value


def apply_position(base: RepeaterRequest, position: Position, payload: str) -> RepeaterRequest:
    req = base.model_copy(deep=True)
    if position.in_ == "body_json":
        data = json.loads(req.body or "{}")
        _set_dotted(data, position.name, payload)
        req.body = json.dumps(data, ensure_ascii=False)
    elif position.in_ == "body_form":
        pairs = parse_qsl(req.body or "", keep_blank_values=True)
        found = False
        for i, (key, _) in enumerate(pairs):
            if key == position.name:
                pairs[i] = (key, payload)
                found = True
        if not found:
            pairs.append((position.name, payload))
        req.body = urlencode(pairs)
    elif position.in_ == "body_raw":
        if "§" in (req.body or ""):
            req.body = (req.body or "").replace("§", payload)
        else:
            req.body = (req.body or "").replace("{{payload}}", payload)
    elif position.in_ == "header":
        req.headers[position.name] = payload
    elif position.in_ == "url":
        parsed = urlsplit(req.url)
        pairs = parse_qsl(parsed.query, keep_blank_values=True)
        found = False
        for i, (key, _) in enumerate(pairs):
            if key == position.name:
                pairs[i] = (key, payload)
                found = True
        if not found:
            pairs.append((position.name, payload))
        req.url = urlunsplit(parsed._replace(query=urlencode(pairs)))
    return req


def _classify(flows: list[Flow]) -> dict[str, Any]:
    groups: dict[tuple[Any, int, str | None], list[Flow]] = {}
    for flow in flows:
        key = (flow.status, flow.size, flow.res_sha256)
        groups.setdefault(key, []).append(flow)
    ordered = sorted(groups.items(), key=lambda item: len(item[1]), reverse=True)
    baseline = ordered[0][0] if ordered else (None, 0, None)
    out = []
    outliers = []
    for (status, size, sha), rows in ordered:
        outlier = status != baseline[0] or abs(size - baseline[1]) > max(60, int(baseline[1] * 0.25))
        item = {
            "status": status,
            "size": size,
            "sha256": sha,
            "count": len(rows),
            "outlier": outlier,
            "sample_flow_id": rows[0].id,
            "sample_url": rows[0].url,
        }
        out.append(item)
        if outlier:
            outliers.append(item)
    return {"groups": out, "outliers": outliers, "baseline": {"status": baseline[0], "size": baseline[1]}}


class IntruderManager:
    def __init__(self, config: Config, tor: TorManager, bus: EventBus) -> None:
        self.config = config
        self.tor = tor
        self.bus = bus
        self.stop_flags: set[str] = set()
        self.tasks: dict[str, asyncio.Task[None]] = {}

    def stop(self, run_id: str) -> None:
        self.stop_flags.add(run_id)

    async def start(
        self,
        run_id: str,
        session_factory: sessionmaker[Session],
    ) -> None:
        task = asyncio.create_task(self._execute(run_id, session_factory))
        self.tasks[run_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(run_id, None))

    async def _execute(self, run_id: str, session_factory: sessionmaker[Session]) -> None:
        db = session_factory()
        try:
            run = db.get(IntruderRun, run_id)
            if not run:
                return
            case = db.get(Case, run.case_id)
            if not case:
                return
            plan = run.plan
            base = RepeaterRequest(**plan["base"])
            positions = [Position(**p) for p in plan["positions"]]
            values = list(plan["payloads"]["values"])
            delay = int(plan.get("delay_ms", 0))
            jitter = int(plan.get("jitter_ms", 0))
            max_requests = int(plan.get("max_requests", 50))
            stop_on = set(plan.get("stop_on", []))
            run.status = "running"
            run.started_at = datetime.now(UTC)
            db.commit()
            self.bus.publish("intruder.started", {"run_id": run_id, "total": max_requests})

            flows: list[Flow] = []
            recent: list[tuple[Any, int, str | None]] = []
            stopped: str | None = None
            started = time.monotonic()
            count = 0

            def stop(reason: str) -> bool:
                nonlocal stopped
                if reason in stop_on:
                    stopped = reason
                    return True
                return False

            for position in positions:
                for payload in values:
                    if run_id in self.stop_flags:
                        stopped = "operator"
                        break
                    if count >= max_requests:
                        stopped = "max_requests"
                        break
                    if time.monotonic() - started > 600:
                        stopped = "time_budget"
                        break
                    request = apply_position(base, position, payload)
                    flow = await send_http(
                        db,
                        case,
                        request,
                        self.config,
                        self.tor,
                        tags=["intruder", position.in_, position.name or "raw"],
                        intruder_run_id=run_id,
                    )
                    flows.append(flow)
                    count += 1
                    run.requests = count
                    db.commit()
                    recent.append((flow.status, flow.size, flow.res_sha256))
                    recent = recent[-3:]
                    body_text = (flow.res_body or "").lower()
                    reason = None
                    if any(word in body_text for word in LOCKOUT_WORDS):
                        reason = "lockout"
                    elif flow.status == 429:
                        reason = "status_429_burst"
                    elif len(recent) == 3 and len(set(recent)) == 1:
                        reason = "identical_3"
                    self.bus.publish(
                        "intruder.progress",
                        {
                            "run_id": run_id,
                            "requests": count,
                            "total": max_requests,
                            "status": flow.status,
                            "size": flow.size,
                            "duration_ms": flow.duration_ms,
                        },
                    )
                    if reason and stop(reason):
                        break
                    sleep_for = delay / 1000
                    if jitter:
                        sleep_for += random.uniform(0, jitter / 1000)
                    if sleep_for:
                        await asyncio.sleep(sleep_for)
                if stopped:
                    break

            summary = _classify(flows)
            summary.update(
                {
                    "requests": count,
                    "stopped": stopped,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "position_count": len(positions),
                    "payload_count": len(values),
                }
            )
            run.result_summary = summary
            run.stopped = stopped
            run.status = "stopped" if stopped else "done"
            run.finished_at = datetime.now(UTC)
            db.commit()
            audit(
                db,
                "intruder.finished",
                resource=f"case:{case.id}",
                detail={"run_id": run_id, "summary": summary},
            )
            db.commit()
            self.bus.publish("intruder.done", {"run_id": run_id, "summary": summary})
        except Exception as exc:
            try:
                run = db.get(IntruderRun, run_id)
                if run:
                    run.status = "failed"
                    run.stopped = str(exc)[:120]
                    run.finished_at = datetime.now(UTC)
                    db.commit()
            except Exception:
                pass
            self.bus.publish("intruder.failed", {"run_id": run_id, "detail": str(exc)})
        finally:
            self.stop_flags.discard(run_id)
            db.close()
