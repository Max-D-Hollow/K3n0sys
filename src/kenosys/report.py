"""Markdown report built from the case graph, not from chat memory."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from .models import Board, Case, Evidence, Finding, Flow, IntruderRun
from .util import scope_summary


def _sev_rank(value: str | None) -> int:
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    return order.get((value or "info").lower(), 5)


def render_report(db: Session, case: Case) -> str:
    findings = sorted(case.findings, key=lambda f: (_sev_rank(f.severity), f.title))
    assets = sorted(case.assets, key=lambda a: (a.kind, a.value))
    flows = db.query(Flow).filter(Flow.case_id == case.id).order_by(Flow.captured_at.desc()).limit(100).all()
    runs = db.query(IntruderRun).filter(IntruderRun.case_id == case.id).order_by(IntruderRun.created_at.desc()).all()
    board = db.get(Board, case.id)
    evidence_count = db.query(Evidence).filter(Evidence.case_id == case.id).count()

    lines: list[str] = []
    lines.append(f"# {case.name}")
    lines.append("")
    lines.append(f"**Caso:** `{case.slug}` · **Modo:** `{case.mode}` · **Estado:** `{case.status}`  ")
    lines.append(f"**Generado:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}  ")
    lines.append(f"**Alcance:** {scope_summary(case.scope or {})}")
    lines.append("")
    if case.notes:
        lines.append("## Notas de encuadre")
        lines.append("")
        lines.append(case.notes)
        lines.append("")

    lines.append("## Resumen")
    lines.append("")
    sev = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    for finding in findings:
        sev[(finding.severity or "info").lower()] = sev.get((finding.severity or "info").lower(), 0) + 1
    lines.append("| Activos | Hallazgos | Evidencia | Flujos | Campañas |")
    lines.append("|---:|---:|---:|---:|---:|")
    lines.append(f"| {len(assets)} | {len(findings)} | {evidence_count} | {len(flows)} | {len(runs)} |")
    lines.append("")
    lines.append(
        "Severidad: "
        + " · ".join(f"**{k}** {v}" for k, v in sev.items() if v)
        if any(sev.values())
        else "Sin hallazgos clasificados todavía."
    )
    lines.append("")

    lines.append("## Activos")
    lines.append("")
    if not assets:
        lines.append("_Sin activos registrados._")
    else:
        lines.append("| Tipo | Valor | Etiqueta | Coordenadas |")
        lines.append("|---|---|---|---|")
        for asset in assets:
            coords = f"{asset.lat:.4f}, {asset.lon:.4f}" if asset.lat is not None and asset.lon is not None else "—"
            lines.append(f"| `{asset.kind}` | `{asset.value}` | {asset.label or '—'} | {coords} |")
    lines.append("")

    lines.append("## Hallazgos")
    lines.append("")
    if not findings:
        lines.append("_Sin hallazgos. Un hallazgo sin activo y sin evidencia sigue siendo una opinión._")
    for finding in findings:
        lines.append(f"### [{finding.severity or 'info'}] {finding.title}")
        lines.append("")
        lines.append(
            f"**Clase:** {finding.klass or '—'} · **Confianza:** {finding.confidence or '—'} · "
            f"**Estado:** {finding.status}  "
        )
        lines.append(f"**Activos:** {', '.join(f'`{a.value}`' for a in finding.assets) or '—'}")
        lines.append("")
        if finding.body:
            lines.append(finding.body)
            lines.append("")
        if finding.evidence:
            lines.append("**Evidencia**")
            lines.append("")
            lines.append("| Tipo | Fuente | SHA-256 | Capturada |")
            lines.append("|---|---|---|---|")
            for ev in finding.evidence:
                lines.append(
                    f"| `{ev.kind}` | {ev.source or '—'} | `{(ev.sha256 or '—')[:16]}…` | "
                    f"{ev.captured_at.strftime('%Y-%m-%d %H:%M') if ev.captured_at else '—'} |"
                )
            lines.append("")

    lines.append("## Tráfico HTTP")
    lines.append("")
    if not flows:
        lines.append("_Sin flujos capturados._")
    else:
        lines.append("| Hora | Método | URL | Estado | Tamaño | ms |")
        lines.append("|---|---|---|---:|---:|---:|")
        for flow in flows[:40]:
            url = flow.url if len(flow.url) <= 110 else flow.url[:107] + "…"
            lines.append(
                f"| {flow.captured_at.strftime('%H:%M:%S') if flow.captured_at else '—'} | `{flow.method}` | "
                f"{url} | {flow.status or '—'} | {flow.size} | {flow.duration_ms} |"
            )
        if len(flows) > 40:
            lines.append(f"| … | | _{len(flows) - 40} flujos más_ | | | |")
    lines.append("")

    lines.append("## Campañas del Intruder")
    lines.append("")
    if not runs:
        lines.append("_Sin campañas ejecutadas._")
    for run in runs:
        summary = run.result_summary or {}
        lines.append(f"### `{run.id[:8]}` · {run.status}")
        lines.append("")
        lines.append(
            f"Peticiones: **{run.requests}** · Parada: `{run.stopped or '—'}` · "
            f"Aprobado por: {run.approved_by or '—'} · Plan: `{run.plan_sha256[:16]}…`"
        )
        groups = summary.get("groups") or []
        if groups:
            lines.append("")
            lines.append("| Estado | Tamaño | Repeticiones | Outlier |")
            lines.append("|---:|---:|---:|---|")
            for group in groups[:12]:
                lines.append(
                    f"| {group.get('status')} | {group.get('size')} | {group.get('count')} | "
                    f"{'sí' if group.get('outlier') else 'no'} |"
                )
        lines.append("")

    if board and board.data:
        cards = board.data.get("cards") or []
        if cards:
            lines.append("## Blackboard")
            lines.append("")
            for card in cards:
                lines.append(f"- **{card.get('title') or 'Tarjeta'}** — {card.get('body') or ''}")
            lines.append("")

    lines.append("## Método y límites")
    lines.append("")
    lines.append(
        "Este informe se genera desde los grafos del caso: activos, hallazgos, evidencia y tráfico. "
        "La evidencia conserva su origen, fecha y hash SHA-256. Las acciones de red se ejecutan bajo "
        "la política del caso; en modo estricto el tráfico de herramientas sale por Tor y las "
        "peticiones HTTP usan SOCKS5 con resolución remota. Una acción autenticada sigue siendo "
        "atribuible y Tor no borra la correlación temporal. No se realizan acciones de borrado de "
        "rastros en el objetivo."
    )
    lines.append("")
    return "\n".join(lines)
