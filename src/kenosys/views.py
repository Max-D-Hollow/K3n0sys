"""JSON views shared by the API routes."""

from __future__ import annotations

from typing import Any

from .models import Asset, Audit, Board, Case, Evidence, Finding, Flow, IntruderRun


def case_view(case: Case, counts: dict[str, int] | None = None) -> dict[str, Any]:
    data = {
        "id": case.id,
        "name": case.name,
        "slug": case.slug,
        "status": case.status,
        "mode": case.mode,
        "scope": case.scope or {},
        "opencode_session": case.opencode_session,
        "notes": case.notes,
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "updated_at": case.updated_at.isoformat() if case.updated_at else None,
    }
    if counts is not None:
        data["counts"] = counts
    return data


def asset_view(asset: Asset) -> dict[str, Any]:
    return {
        "id": asset.id,
        "case_id": asset.case_id,
        "kind": asset.kind,
        "value": asset.value,
        "label": asset.label,
        "lat": asset.lat,
        "lon": asset.lon,
        "attrs": asset.attrs or {},
        "first_seen": asset.first_seen.isoformat() if asset.first_seen else None,
        "updated_at": asset.updated_at.isoformat() if asset.updated_at else None,
    }


def finding_view(finding: Finding, with_evidence: bool = False) -> dict[str, Any]:
    data = {
        "id": finding.id,
        "case_id": finding.case_id,
        "title": finding.title,
        "severity": finding.severity,
        "klass": finding.klass,
        "confidence": finding.confidence,
        "status": finding.status,
        "body": finding.body,
        "created_at": finding.created_at.isoformat() if finding.created_at else None,
        "updated_at": finding.updated_at.isoformat() if finding.updated_at else None,
        "asset_ids": [asset.id for asset in finding.assets],
    }
    if with_evidence:
        data["evidence"] = [evidence_view(e) for e in finding.evidence]
    return data


def evidence_view(evidence: Evidence) -> dict[str, Any]:
    return {
        "id": evidence.id,
        "case_id": evidence.case_id,
        "finding_id": evidence.finding_id,
        "kind": evidence.kind,
        "source": evidence.source,
        "sha256": evidence.sha256,
        "path": evidence.path,
        "body": evidence.body,
        "attrs": evidence.attrs or {},
        "captured_at": evidence.captured_at.isoformat() if evidence.captured_at else None,
    }


def flow_summary(flow: Flow) -> dict[str, Any]:
    return {
        "id": flow.id,
        "case_id": flow.case_id,
        "intruder_run_id": flow.intruder_run_id,
        "upstream_host": flow.upstream_host,
        "scheme": flow.scheme,
        "method": flow.method,
        "url": flow.url,
        "status": flow.status,
        "size": flow.size,
        "duration_ms": flow.duration_ms,
        "tags": flow.tags or [],
        "captured_at": flow.captured_at.isoformat() if flow.captured_at else None,
    }


def intruder_view(run: IntruderRun, include_plan: bool = True) -> dict[str, Any]:
    return {
        "id": run.id,
        "case_id": run.case_id,
        "flow_id": run.flow_id,
        "status": run.status,
        "requests": run.requests,
        "stopped": run.stopped,
        "approved_by": run.approved_by,
        "plan_sha256": run.plan_sha256,
        "plan": run.plan if include_plan else None,
        "result_summary": run.result_summary or {},
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def board_view(board: Board | None) -> dict[str, Any]:
    return {"data": (board.data if board else {}) or {}, "updated_at": board.updated_at.isoformat() if board else None}


def audit_view(row: Audit) -> dict[str, Any]:
    return {
        "id": row.id,
        "at": row.at.isoformat() if row.at else None,
        "actor": row.actor,
        "action": row.action,
        "resource": row.resource,
        "detail": row.detail or {},
        "ip": row.ip,
    }
