# SPDX-License-Identifier: Apache-2.0
"""Internal workspace API (Spec 053 §7; ADR-052).

``POST /api/v2/workspace/runs`` runs one program over session files and
registers its declared outputs as DERIVED session attachments.  The
route answers 404 unless ``WORKSPACE_ENABLED`` is set.  The gateway is
the only caller; the principal comes from the trusted principal header,
and the tenant from the request (like the data routes).
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from retriva.data_access.api import CORRELATION_HEADER, _principal, _tenant
from retriva.workspace.service import (
    MAX_CODE_CHARS,
    MAX_INPUTS,
    MAX_OUTPUTS,
    WorkspaceError,
    get_workspace_service,
)

router = APIRouter(prefix="/api/v2/workspace", tags=["workspace"])


def _enabled() -> None:
    from retriva.config import settings
    if not settings.workspace_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=MAX_CODE_CHARS)
    inputs: List[str] = Field(default_factory=list, max_length=MAX_INPUTS)
    # Spec 062 R-5: may be empty; working files are kept but not listed
    # for the person by default.
    outputs: List[str] = Field(default_factory=list, max_length=MAX_OUTPUTS)
    working_outputs: List[str] = Field(default_factory=list,
                                       max_length=MAX_OUTPUTS)
    purpose: Optional[str] = Field(default=None, max_length=200)


@router.post("/runs")
def create_run(body: RunBody, request: Request):
    _enabled()
    principal = _principal(request)
    tenant = _tenant(request)
    try:
        return get_workspace_service().run(
            tenant_id=tenant, principal=principal,
            session_id=body.session_id, code=body.code,
            inputs=body.inputs, outputs=body.outputs, purpose=body.purpose,
            working_outputs=body.working_outputs,
            correlation_id=request.headers.get(CORRELATION_HEADER))
    except WorkspaceError as err:
        return JSONResponse(status_code=err.http_status,
                            content=err.to_dict())
