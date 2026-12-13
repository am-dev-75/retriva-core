# SPDX-License-Identifier: Apache-2.0
"""Core migration provider for the ``core.data_access`` stream (Spec 053;
ADR-052).  Registered by the Core migration CLI next to ``core.platform``
(Core→Core import only)."""

from __future__ import annotations

from pathlib import Path
from typing import List

from retriva.infrastructure.postgres.migrations import (
    CORE_PROVIDER_ID,
    SqlMigrationProvider,
)

DATA_ACCESS_STREAM_ID = "core.data_access"
DATA_ACCESS_SQL_DIR = Path(__file__).resolve().parent / "sql"


def data_access_provider() -> SqlMigrationProvider:
    """The query audit (V001), the workspace run records (V002) and
    the generic-write capture and audit (V003, Spec 056): schema,
    tables, functions, forced RLS and grants."""
    return SqlMigrationProvider(
        provider_id=CORE_PROVIDER_ID,
        stream_id=DATA_ACCESS_STREAM_ID,
        sql_dir=DATA_ACCESS_SQL_DIR,
        dependencies=("core.platform",),
        required_roles=("retriva_migrator", "retriva_core",
                        "retriva_data_write_capture",
                        "retriva_agent_data_derive"),
    )


MIGRATION_PROVIDERS: List[SqlMigrationProvider] = [data_access_provider()]
