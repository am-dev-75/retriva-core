# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from fastapi import FastAPI
from contextlib import asynccontextmanager
# Retriva API v1 was removed by Spec 027 / ADR-032; only the
# supported v2 surface (and extension-provided routers) is
# registered.
from retriva.ingestion_api.routers import v2_documents, v2_jobs, v2_artifacts, v2_discovery, v2_metadata, v2_retrieval, v2_kbs, v2_sessions
from retriva.indexing.qdrant_store import init_collection, get_client
from retriva.domain.kb import seed_default_kb
from retriva.logger import get_logger

logger = get_logger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Initializing Modular Injection API...")
    # Durable jobs tenant posture (Spec 025 §3.12): the fixed-resolver
    # tenant is MANDATORY and validated at startup (fail fast; never a
    # mid-request 500). No authenticated resolver is enabled in the
    # current deployment posture, so the server-configured tenant must
    # be present before the API accepts traffic.
    try:
        from retriva.jobs.tenant import tenant_resolver
        tenant_resolver()
    except Exception as e:
        logger.error(
            f"Durable jobs tenant configuration invalid: "
            f"{e.__class__.__name__}: {e}")
        raise
    try:
        client = get_client()
        init_collection(client)
    except Exception as e:
        logger.error(f"Failed to initialize Qdrant during startup: {e}")

    # Seed the KB registry (idempotent). Logged-and-continued on failure so
    # startup behavior is preserved; the Phase 2 KB API surface will report a
    # clear error if the registry is unavailable at request time.
    try:
        seed_default_kb()
    except Exception as e:
        logger.error(f"Failed to seed KBs during startup: {e}")

    # Load extensions (no-op if RETRIVA_EXTENSIONS is empty)
    from retriva.registry import CapabilityRegistry
    CapabilityRegistry().load_extensions()

    # Validate the global reranking configuration. Non-strict mode (default):
    # log-and-continue, matching the Qdrant init convention; strict mode
    # (RETRIEVAL_RERANK_STRICT_STARTUP_VALIDATION=true) FAILS startup — the
    # raise must happen outside the log-and-continue handler below.
    try:
        from retriva.qa.reranking import refresh_reranker_health, validate_rerank_config
        reranker_issues = validate_rerank_config()
        refresh_reranker_health()
        for issue in reranker_issues:
            message = f"Reranker config issue: {issue['message']}"
            if issue["level"] == "error":
                logger.error(message)
            else:
                logger.warning(message)
    except Exception as e:
        logger.error(f"Reranker validation failed during startup: {e}")
    # Strict-mode enforcement (raises RerankStartupError → startup fails).
    from retriva.qa.reranking import enforce_rerank_startup
    enforce_rerank_startup()

    # Mount extension-provided API routers (e.g. CRM Assistant).
    try:
        from retriva.registry import CapabilityRegistry as _Reg
        reg = _Reg()
        for cap_name in list(reg.list_capabilities().keys()):
            if cap_name.endswith("_api_router"):
                try:
                    provider = reg.get(cap_name)
                    router = getattr(provider, "router", None)
                    if router is not None:
                        app.include_router(router)
                        logger.info(f"Mounted extension router: {cap_name}")
                except Exception as e:
                    logger.error(f"Failed to mount extension router {cap_name}: {e}")
    except Exception as e:
        logger.error(f"Extension router discovery failed: {e}")

    # Best-effort expiration sweep for session attachments/artifacts.
    try:
        from retriva.config import settings as _settings
        if getattr(_settings, "session_sweep_on_startup", True):
            from retriva.session.lifecycle import sweep_expired
            sweep_expired()
    except Exception as e:
        logger.error(f"Session expiration sweep failed on startup: {e}")

    yield
    # Shutdown
    logger.info("Shutting down API...")

from retriva.config import VERSION

app = FastAPI(
    title="Retriva Modular Injection API",
    version=VERSION,
    description="REST API for injecting documents into the Retriva RAG pipeline.",
    lifespan=lifespan
)

from retriva.middleware.collection import CollectionMiddleware
app.add_middleware(CollectionMiddleware)

@app.get("/")
async def root():
    """Returns basic API information."""
    return {
        "app": "Retriva Modular Injection API",
        "version": VERSION,
        "api_v2": "/api/v2"
    }

@app.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "ok"}


# Spec 030 / ADR-035: map a genuine durable-job idempotency conflict (a
# reused idempotency key with a materially different canonical input) to
# a bounded HTTP 409 at the v2 API boundary.  It must never surface as
# HTTP 500, and must not leak SQL, paths, fingerprints, or content.
from fastapi.responses import JSONResponse  # noqa: E402

from retriva.jobs.errors import IdempotencyConflictError  # noqa: E402


@app.exception_handler(IdempotencyConflictError)
async def _idempotency_conflict_handler(request, exc):
    return JSONResponse(
        status_code=409,
        content={
            "error_code": "upload_idempotency_conflict",
            "message": ("Idempotency key was already used with a "
                        "different input; submit the original input or "
                        "use a new submission."),
        },
    )


app.include_router(v2_discovery.router)
app.include_router(v2_documents.router)
app.include_router(v2_jobs.router)
app.include_router(v2_artifacts.router)
app.include_router(v2_metadata.router)
app.include_router(v2_retrieval.router)
app.include_router(v2_kbs.router)
app.include_router(v2_sessions.router)

# Spec 052: change sets (answers 404 unless CHANGE_SETS_ENABLED).
from retriva.change_sets.api import router as _change_sets_router  # noqa: E402
app.include_router(_change_sets_router)
from retriva.chat_history.api import router as _chat_store_router  # noqa: E402
app.include_router(_chat_store_router)

# Spec 053 / ADR-052: data views and read-only queries for the assistant.
# Every route answers 404 unless DATA_QUERY_ENABLED is set.
from retriva.data_access.api import router as _data_access_router  # noqa: E402
app.include_router(_data_access_router)

# Spec 056 / ADR-053: the generic write operation joins the change-set
# catalog only when DATA_WRITE_ENABLED is set (W-8).
from retriva.config import settings as _settings_for_writes  # noqa: E402
if _settings_for_writes.data_write_enabled:
    from retriva.data_access.write_operation import (  # noqa: E402
        register_write_operation,
    )
    register_write_operation()

# Spec 053 §7: sandboxed Python over session files.  The route answers
# 404 unless WORKSPACE_ENABLED is set.
from retriva.workspace.api import router as _workspace_router  # noqa: E402
app.include_router(_workspace_router)
