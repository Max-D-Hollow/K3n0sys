"""mitmproxy addon: hand captured flows to the Kenosys API.

This file is executed inside mitmdump, not inside the FastAPI process. It keeps
the transport deliberately boring: one JSON POST per completed flow, with the
per-run token and the active case id provided through the environment.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from mitmproxy import http

API = os.environ.get("KENOSYS_API", "http://127.0.0.1:8766").rstrip("/")
TOKEN = os.environ.get("KENOSYS_TOKEN", "")
CASE_ID = os.environ.get("KENOSYS_CASE_ID", "")
MAX_BODY = int(os.environ.get("KENOSYS_MAX_BODY", str(1024 * 1024)))


def _text(message: http.Message) -> str:
    try:
        raw = message.get_text(strict=False)
    except Exception:
        raw = ""
    if len(raw) > MAX_BODY:
        return raw[:MAX_BODY] + "\n… cuerpo truncado …"
    return raw


class KenosysAddon:
    def response(self, flow: http.HTTPFlow) -> None:
        if not CASE_ID or not TOKEN:
            return
        if (
            flow.request.host in {"127.0.0.1", "localhost"}
            and flow.request.port == 8766
            and flow.request.path.startswith("/api/internal")
        ):
            return
        response = flow.response
        started = getattr(flow.request, "timestamp_start", None)
        ended = getattr(response, "timestamp_end", None) if response else None
        duration = int((ended - started) * 1000) if started and ended else 0
        payload = {
            "case_id": CASE_ID,
            "upstream_host": flow.request.host,
            "scheme": flow.request.scheme,
            "method": flow.request.method,
            "url": flow.request.pretty_url,
            "req_headers": dict(flow.request.headers),
            "req_body": _text(flow.request),
            "status": response.status_code if response else None,
            "res_headers": dict(response.headers) if response else {},
            "res_body": _text(response) if response else "",
            "duration_ms": duration,
            "tags": ["proxy"],
            "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{API}/api/internal/flows",
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Kenosys-Token": TOKEN,
            },
        )
        try:
            urllib.request.urlopen(request, timeout=4).read()
        except (urllib.error.URLError, TimeoutError, OSError):
            pass


addons = [KenosysAddon()]
