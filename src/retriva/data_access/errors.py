# SPDX-License-Identifier: Apache-2.0
"""Typed, actionable errors of the query service (Spec 053 §6.4)."""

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
}


class DataAccessError(Exception):
    """A query the service refuses or could not run.  ``message`` is
    written for the model: it says what was wrong and what to try."""

    def __init__(self, code: str, message: str, *,
                 position: Optional[int] = None,
                 suggestions: Optional[List[str]] = None) -> None:
        if code not in ERROR_STATUS:
            raise ValueError(f"unknown data-access error code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.position = position
        self.suggestions = list(suggestions or [])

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
        return body
