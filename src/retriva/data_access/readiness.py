# SPDX-License-Identifier: Apache-2.0
"""Readiness of the assistant's data capabilities (Spec 053 §11, A-35).

Each capability reports ``enabled``, ``disabled`` or ``degraded``:
- ``data_query``: enabled when the setting is on, the reader credential
  is configured and at least one declared view validated; degraded when
  the setting is on but one of those fails (the tools then return
  UNAVAILABLE or list no view);
- ``workspace``: enabled when the setting is on and the runner answers
  its health check; degraded when it does not (runs return
  UNAVAILABLE).

With a setting off nothing is contacted: no database query, no runner
call.  Bounded output: counts and view names only, never rows, tenants
or credentials.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any, Dict, List, Optional


def _runner_healthy(url: str, timeout_s: float = 2.0) -> bool:
    if not url:
        return False
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health",
                                    timeout=timeout_s) as resp:
            return json.load(resp).get("status") == "ok"
    except Exception:  # noqa: BLE001 — any failure is "not healthy"
        return False


def data_capabilities(settings=None, query_service=None,
                      runner_healthy=None) -> Dict[str, Any]:
    if settings is None:
        from retriva.config import settings as _settings
        settings = _settings
    out: Dict[str, Any] = {"data_query": "disabled", "workspace": "disabled",
                           "valid_views": None}
    invalid: Optional[List[str]] = None
    if settings.data_query_enabled:
        try:
            if query_service is None:
                from retriva.data_access.service import get_query_service
                query_service = get_query_service()
            status = query_service.status()
            out["valid_views"] = int(status.get("valid_views") or 0)
            invalid = sorted(status.get("invalid_views") or [])
            ok = (status.get("reader_configured") and status.get("validated")
                  and out["valid_views"] > 0)
            out["data_query"] = "enabled" if ok else "degraded"
        except Exception:  # noqa: BLE001 — readiness never fails
            out["data_query"] = "degraded"
            out["valid_views"] = 0
    if invalid:
        out["invalid_views"] = invalid
    if getattr(settings, "data_write_enabled", False):
        # Spec 056: reported only when enabled (flag-off output unchanged).
        try:
            from retriva.data_access.write_service import get_write_service
            status = get_write_service().status()
            ok = (status.get("writer_configured") and status.get("validated")
                  and int(status.get("valid_tables") or 0) > 0)
            out["data_write"] = "enabled" if ok else "degraded"
            out["valid_writable_tables"] = int(
                status.get("valid_tables") or 0)
            if status.get("invalid_tables"):
                out["invalid_writable_tables"] = sorted(
                    status["invalid_tables"])
        except Exception:  # noqa: BLE001 — readiness never fails
            out["data_write"] = "degraded"
    if settings.workspace_enabled:
        check = runner_healthy or _runner_healthy
        out["workspace"] = ("enabled"
                            if check(settings.workspace_runner_url)
                            else "degraded")
    return out
