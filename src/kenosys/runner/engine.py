"""Subprocess runner with timeouts, cancellation and an auditable decision."""

from __future__ import annotations

import asyncio
import os
import shutil
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from ..config import Config
from ..events import EventBus
from ..models import Case, Exploration
from ..network import TorManager, netns_status
from ..util import audit
from .policy import PolicyDecision, evaluate

MAX_OUTPUT = 2 * 1024 * 1024
DEFAULT_TIMEOUT = 180


def exploration_view(row: Exploration) -> dict[str, Any]:
    return {
        "id": row.id,
        "case_id": row.case_id,
        "session_id": row.session_id,
        "intent": row.intent,
        "tool": row.tool,
        "argv": row.argv,
        "decision": row.decision,
        "noise": row.noise,
        "status": row.status,
        "exit_code": row.exit_code,
        "output": row.output,
        "error": row.error,
        "reason": row.reason,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


class Runner:
    def __init__(self, config: Config, tor: TorManager, bus: EventBus) -> None:
        self.config = config
        self.tor = tor
        self.bus = bus
        self._active: dict[int, asyncio.subprocess.Process] = {}

    def preview(self, case: Case, tool: str, argv: list[str], intent: str, acknowledge: bool) -> PolicyDecision:
        return evaluate(
            case,
            tool,
            argv,
            intent,
            self.config,
            netns_status(self.config)["ready"],
            acknowledge_direct=acknowledge,
        )

    async def execute(
        self,
        db: Session,
        case: Case,
        tool: str,
        argv: list[str],
        intent: str,
        acknowledge_direct: bool,
    ) -> Exploration:
        decision = self.preview(case, tool, argv, intent, acknowledge_direct)
        row = Exploration(
            case_id=case.id,
            session_id=case.opencode_session,
            intent=intent,
            tool=tool,
            argv=argv,
            decision=decision.decision,
            noise=decision.noise,
            status="blocked" if not decision.allowed else "running",
            reason=decision.reason,
            started_at=datetime.now(UTC),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        self.bus.publish("run.updated", {"run": exploration_view(row)})
        audit(
            db,
            "run.preview",
            resource=f"case:{case.id}",
            detail={"tool": tool, "argv": argv, "decision": decision.as_dict()},
        )
        db.commit()
        if not decision.allowed:
            row.finished_at = datetime.now(UTC)
            db.commit()
            return row

        program = shutil.which(tool)
        if not program:
            row.status = "failed"
            row.error = f"Binario no encontrado: {tool}"
            row.finished_at = datetime.now(UTC)
            db.commit()
            return row

        cmd = [program, *decision.prepared_argv]
        if decision.route == "netns":
            cmd = ["ip", "netns", "exec", str(self.config.get("network.netns", "kns")), *cmd]

        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", str(self.config.data_dir)),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "HISTFILE": "/dev/null",
            "HISTSIZE": "0",
            "TMPDIR": str(self.config.tmp_dir),
            "NO_AT_BRIDGE": "1",
            "DO_NOT_TRACK": "1",
            "NO_COLOR": "1",
            "TERM": "dumb",
        }
        self.config.tmp_dir.mkdir(parents=True, exist_ok=True)
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
            self._active[row.id] = proc
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=DEFAULT_TIMEOUT)
            text = out.decode("utf-8", "replace")
            if len(text) > MAX_OUTPUT:
                text = text[:MAX_OUTPUT] + "\n… salida truncada …"
            row.output = text
            row.exit_code = proc.returncode
            row.status = "done" if proc.returncode == 0 else "failed"
            if proc.returncode != 0:
                row.error = f"exit {proc.returncode}"
        except TimeoutError:
            if proc:
                proc.kill()
                await proc.wait()
            row.status = "failed"
            row.error = f"timeout tras {DEFAULT_TIMEOUT}s"
        except Exception as exc:
            row.status = "failed"
            row.error = str(exc)
        finally:
            self._active.pop(row.id, None)
            row.finished_at = datetime.now(UTC)
            db.commit()
            self.bus.publish("run.updated", {"run": exploration_view(row)})
            audit(
                db,
                "run.finished",
                resource=f"case:{case.id}",
                detail={
                    "run_id": row.id,
                    "status": row.status,
                    "exit": row.exit_code,
                    "route": decision.route,
                },
            )
            db.commit()
        return row

    async def cancel(self, run_id: int) -> bool:
        proc = self._active.get(run_id)
        if not proc:
            return False
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=5)
        except (ProcessLookupError, TimeoutError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return True
