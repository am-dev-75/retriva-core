# SPDX-License-Identifier: Apache-2.0
"""The process-wide change-set service (Spec 052 §6, OP-1).

Built on first use from Core settings: the PostgreSQL store, the
process-wide operation registry and the default-role permission checker.
Tests replace it with :func:`set_change_set_service`.
"""

from __future__ import annotations

import threading
from typing import Optional

from retriva.change_sets.operations import operation_registry
from retriva.change_sets.service import ChangeSetService, default_role_checker

_lock = threading.Lock()
_service: Optional[ChangeSetService] = None


def default_permissions(raw: str) -> list:
    return [p.strip() for p in (raw or "").split(",") if p.strip()]


def get_change_set_service() -> ChangeSetService:
    global _service
    with _lock:
        if _service is None:
            from retriva.change_sets.postgres import PostgresChangeSetStore
            from retriva.config import settings
            from retriva.infrastructure.postgres.config import (
                get_platform_settings)
            _service = ChangeSetService(
                PostgresChangeSetStore(get_platform_settings()),
                operation_registry(),
                default_role_checker(default_permissions(
                    settings.change_sets_default_permissions)))
        return _service


def set_change_set_service(service: Optional[ChangeSetService]) -> None:
    """Test seam: install a service, or ``None`` to rebuild on next use."""
    global _service
    with _lock:
        _service = service
