# SPDX-License-Identifier: Apache-2.0
"""Typed, actionable errors of the query service (Spec 053 §6.4) and of
generic writes (Spec 056 §6.7)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

#: Error code -> HTTP status of the internal API.
ERROR_STATUS = {
    "SYNTAX_ERROR": 400,
    "UNKNOWN_VIEW": 400,
    "UNKNOWN_COLUMN": 400,
    "FUNCTION_NOT_ALLOWED": 400,
    "NOT_A_SELECT": 400,
    "INVALID_SAVE_NAME": 400,
    "QUERY_FAILED": 400,
    "VIEW_NOT_PERMITTED": 403,
    "TIMEOUT": 408,
    "RESULT_TOO_LARGE": 400,
    "BUDGET_EXHAUSTED": 429,
    "UNAVAILABLE": 503,
    # Spec 056 §6.7: generic writes.
    "NOT_A_WRITE": 400,
    "TABLE_NOT_WRITABLE": 400,
    "COLUMN_NOT_WRITABLE": 400,
    "STATEMENT_NOT_ALLOWED": 400,
    "UNBOUNDED_WRITE": 400,
    "NO_ROWS_MATCHED": 400,
    "TOO_MANY_ROWS": 400,
    "UNIQUE_VIOLATION": 409,
    "FOREIGN_KEY_VIOLATION": 409,
    "CHECK_VIOLATION": 400,
    "NOT_PERMITTED": 403,
}


class DataAccessError(Exception):
    """A query the service refuses or could not run.  ``message`` is
    written for the model: it says what was wrong and what to try."""

    def __init__(self, code: str, message: str, *,
                 position: Optional[int] = None,
                 suggestions: Optional[List[str]] = None,
                 conflict: Optional[Dict[str, Any]] = None) -> None:
        if code not in ERROR_STATUS:
            raise ValueError(f"unknown data-access error code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.position = position
        self.suggestions = list(suggestions or [])
        #: Spec 060 R-4: the categorical facts of a unique conflict
        #: (constraint, key, owner, view to read).
        self.conflict = dict(conflict) if conflict else None

    @property
    def http_status(self) -> int:
        return ERROR_STATUS[self.code]

    def to_dict(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {"error_code": self.code,
                                "message": self.message}
        if self.position is not None:
            body["position"] = self.position
        if self.suggestions:
            body["suggestions"] = self.suggestions
        if self.conflict:
            body["conflict"] = self.conflict
        return body
