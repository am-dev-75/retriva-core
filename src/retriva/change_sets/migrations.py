# SPDX-License-Identifier: Apache-2.0
"""Core migration provider for the ``core.change_sets`` stream (Spec 052;
ADR-051).  Registered by the Core migration CLI next to ``core.platform``
(Core→Core import only)."""

from __future__ import annotations

from pathlib import Path
from typing import List

from retriva.infrastructure.postgres.migrations import (
    CORE_PROVIDER_ID,
    SqlMigrationProvider,
)

CHANGE_SETS_STREAM_ID = "core.change_sets"
CHANGE_SETS_SQL_DIR = Path(__file__).resolve().parent / "sql"


def change_sets_provider() -> SqlMigrationProvider:
    """The change-set store: schema, tables, forced RLS and grants."""
    return SqlMigrationProvider(
        provider_id=CORE_PROVIDER_ID,
        stream_id=CHANGE_SETS_STREAM_ID,
        sql_dir=CHANGE_SETS_SQL_DIR,
        dependencies=("core.platform",),
        required_roles=("retriva_migrator", "retriva_core"),
    )


MIGRATION_PROVIDERS: List[SqlMigrationProvider] = [change_sets_provider()]
