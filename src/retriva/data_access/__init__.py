# SPDX-License-Identifier: Apache-2.0
"""Generic read-only data access for the assistant (Spec 053; ADR-052).

Modules declare views (:mod:`retriva.data_access.views`); the query
service (:mod:`retriva.data_access.service`) runs model-written SELECT
queries over them as a read-only role, within the trusted tenant, with
caps and an audit row per query.
"""

from retriva.data_access.views import (  # noqa: F401
    ViewColumn,
    ViewDeclaration,
    ViewExample,
    register_view,
    register_views,
)
# Spec 056: writable-table declarations for module extension hooks.
from retriva.data_access.writes import (  # noqa: F401,E402
    WritableColumn,
    WritableTable,
    register_writable_table,
    register_writable_tables,
)
