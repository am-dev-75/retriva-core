# SPDX-License-Identifier: Apache-2.0
"""Core migration provider for the ``core.chat`` stream (Spec 042;
ADR-046).  Registered by the Core migration CLI next to ``core.platform``
(Core→Core import only).  The down migration carries its own refusal
while any conversation exists."""

from __future__ import annotations

from pathlib import Path
from typing import List

from retriva.infrastructure.postgres.migrations import (
    CORE_PROVIDER_ID,
    SqlMigrationProvider,
)

CHAT_STREAM_ID = "core.chat"
CHAT_SQL_DIR = Path(__file__).resolve().parent / "sql"


def chat_provider() -> SqlMigrationProvider:
    """The conversation store: schema, tables, forced RLS and grants."""
    return SqlMigrationProvider(
        provider_id=CORE_PROVIDER_ID,
        stream_id=CHAT_STREAM_ID,
        sql_dir=CHAT_SQL_DIR,
        dependencies=("core.platform",),
        required_roles=("retriva_migrator", "retriva_core"),
    )


MIGRATION_PROVIDERS: List[SqlMigrationProvider] = [chat_provider()]
