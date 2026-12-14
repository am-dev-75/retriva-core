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

from pathlib import Path
from pydantic import BeforeValidator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Annotated, Any, Optional


def _optional_limit(value: Any) -> Any:
    """Spec 058: an unset or empty spending limit means no limit."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return value


#: Spec 058 P-1: an output-token ceiling, off unless the operator sets it
#: (the provider plan caps token spend).
OptionalTokens = Annotated[Optional[int], BeforeValidator(_optional_limit)]


def max_tokens_kwargs(value: Optional[int]) -> dict:
    """Spec 058 R-8: ``max_tokens`` only when a ceiling is set; otherwise
    the request leaves it out and the model answers up to its maximum."""
    return {} if value is None else {"max_tokens": int(value)}

VERSION = "1.5.1"

class Settings(BaseSettings):
    mirror_base_path: str = str((Path(__file__).resolve().parent / "mirror").resolve())
    canonical_base_url: str = "https://wiki.dave.eu"
    
    qdrant_url: str = "http://192.168.1.64:6333"
    retriva_default_collection: str = "retriva_chunks"
    local_openai_api_key: str = "sk-mock-key"
    openrouter_openai_api_key: str = ""
    
    # Embedding model
    embedding_base_url: str = "https://openrouter.ai/api/v1"
    embedding_model: str = "baai/bge-m3"
    embedding_dimension: int = 1024
    embedding_openai_api_key: Optional[str] = None

    # Visual model
    visual_base_url: str = "https://openrouter.ai/api/v1"
    visual_model: str = "qwen/qwen3-vl-32b-instruct"
    visual_openai_api_key: Optional[str] = None
    # Spec 058: optional; unset leaves max_tokens out of the request.
    visual_max_tokens: OptionalTokens = None
    visual_temperature: float = 0.0
    # Resilience controls for the VLM image-description calls. Vision models
    # routed through OpenRouter (e.g. qwen/qwen3-vl-*) are frequently
    # rate-limited upstream (HTTP 429). Without retries a transient 429
    # silently discards a figure's description; without pacing the tight
    # enrichment loop *triggers* the throttling. These settings make the
    # behaviour explicit and tunable.
    visual_max_retries: int = 5            # extra attempts on 429 / transient errors
    visual_retry_base_delay: float = 2.0   # seconds; doubled each retry (capped)
    visual_retry_max_delay: float = 60.0   # seconds; ceiling for backoff
    visual_inter_call_delay: float = 0.0   # seconds to sleep between images (pacing)
    
    # Chat model
    chat_base_url: str = "https://openrouter.ai/api/v1"
    chat_model: str = "qwen/qwen3.5-27b"
    # chat_model: str = "minimax/minimax-m2.7"
    chat_openai_api_key: str = ""
    chat_temperature: float = 0.0
    chat_top_p: float = 0.9
    # Spec 058: optional; unset leaves max_tokens out of the request.
    chat_max_tokens: OptionalTokens = None
    # Reasoning effort for models that support it (e.g. OpenAI o-series,
    # DeepSeek-R1 via OpenRouter).  Values: "low", "medium", "high".
    # None/empty = not sent (model default).
    chat_reasoning_effort: Optional[str] = None
    # Reasoning effort for agent-loop tool-calling completions.  The agent
    # path carries the full extension tool catalog and a large trusted-
    # context prompt; reasoning models can otherwise spend the entire
    # CHAT_MAX_TOKENS budget on hidden reasoning and return neither a tool
    # call nor visible content (the Gateway then reports that no tool ran).
    # "low" keeps tool selection decisive.  None/empty falls back to
    # chat_reasoning_effort (or the model default when that is unset too).
    agent_reasoning_effort: Optional[str] = "low"

    # System prompt override for the QA answerer.  When set (non-empty), this
    # string is used as the system prompt template INSTEAD of the built-in
    # default defined in ``retriva.qa.prompting.build_prompt``.  The template
    # may reference two placeholders that are substituted at runtime:
    #   {source_list}  — the numbered list of cited sources
    #   {context}      — the concatenated <source>…</source> context blocks
    # If the placeholders are absent the override is used verbatim and the
    # context/sources are appended automatically.  Leave unset to use the
    # default Retriva grounded-QA prompt.  This is the primary hook used by
    # Retriva Pro deployments and per-customer customisations.
    system_prompt_override: Optional[str] = None

    # Task model — a separate LLM for non-conversational batch tasks
    # (extraction, classification, summarization) used by extensions like
    # the CRM Assistant.  When any field is empty, it falls back to the
    # corresponding ``chat_*`` setting, so this is fully backward-compatible.
    # Deployments can point this at a smaller/faster/cheaper model optimized
    # for structured output while keeping the chat model for conversations.
    task_base_url: str = ""
    task_model: str = ""
    task_openai_api_key: str = ""
    task_temperature: float = 0.0
    # Reasoning effort for task LLM calls.  Defaults to 'low' — batch tasks
    # (extraction, ICP generation) must not inherit the chat 'xhigh' effort,
    # which causes multi-minute generations and provider gateway timeouts.
    task_reasoning_effort: str = "low"
    # Spec 058: optional; unset falls back to CHAT_MAX_TOKENS, then to none.
    task_max_tokens: OptionalTokens = None
    # System prompt for the task LLM.  When empty, a built-in default is
    # used that instructs the model to behave as a precise extraction /
    # classification / summarization assistant.  This is distinct from the
    # chat system prompt (``system_prompt_override``) because the task LLM
    # serves a different purpose: structured data extraction, not
    # conversational RAG.
    task_system_prompt: str = ""
    
    # Storage and Persistence
    storage_path: str = str((Path(__file__).resolve().parent.parent.parent / "storage").resolve())
    kb_mapping_db: str = str((Path(__file__).resolve().parent.parent.parent / "storage" / "kb_mappings.db").resolve())
    artifacts_path: str = str((Path(__file__).resolve().parent.parent.parent / "storage" / "artifacts").resolve())
    
    # Retriva constitution
    retriva_constitution: str = str((Path(__file__).resolve().parent.parent.parent / ".agent" / "rules" / "retriva-constitution.md").resolve())

    # Retrieval
    retriever_top_k: int = 20
    retrieval_fetch_k_multiplier: int = 5
    retrieval_max_chunks_per_doc: int = 3
    # Skip the per-document diversity cap when the candidate pool contains only
    # ONE distinct document. With a single-document corpus the cap has nothing
    # to diversify against and merely truncates the reranker's best chunks to
    # ``retrieval_max_chunks_per_doc`` (e.g. 3), which starves the context and
    # can let marginally-higher-scoring but off-topic chunks crowd out the
    # relevant section. When True, single-doc queries keep up to ``top_k``
    # reranked chunks instead.
    retrieval_single_doc_bypass_diversity: bool = True
    retrieval_metadata_boost: float = 0.1
    
    # Retrieval re-ranking (two-stage)
    #
    # The reranker is GLOBAL: one provider + one model serve every knowledge
    # base, retrieval operation, user, and customer. There is deliberately no
    # per-KB reranker configuration.
    enable_retrieval_reranking: bool = True
    # Provider selection (global). Empty (default) = legacy behavior: the
    # Cohere-compatible /rerank transport ("openrouter") — unchanged for
    # existing deployments. Supported: "openrouter" (alias "cohere") and
    # "bedrock" (Amazon Bedrock Rerank).
    retrieval_rerank_provider: str = ""
    retrieval_rerank_model: str = "cohere/rerank-v3.5"
    retrieval_rerank_base_url: str = "https://openrouter.ai/api/v1"
    retrieval_rerank_api_key: Optional[str] = None
    # Amazon Bedrock (used when retrieval_rerank_provider == "bedrock").
    # Region falls back to AWS_REGION / AWS_DEFAULT_REGION. Credentials are
    # NOT stored here: boto3's standard chain applies (AWS_* env vars,
    # shared config files, or the workload IAM role — recommended).
    retrieval_rerank_aws_region: str = ""
    # Strict startup validation: when true, both Retriva APIs FAIL to start
    # on invalid reranking configuration (unsupported provider, missing
    # region, unsupported SDK operation, invalid endpoint, invalid numeric
    # settings, EU-region-policy violations). Default (false) preserves the
    # legacy log-and-continue behavior with a degraded-configuration status.
    retrieval_rerank_strict_startup_validation: bool = False
    # EU region enforcement (bedrock provider, opt-in): reject regions not
    # in RETRIEVAL_RERANK_ALLOWED_AWS_REGIONS, model-ARN/region mismatches,
    # and unsafe endpoint overrides. No rerouting, no provider fallback.
    retrieval_rerank_enforce_eu_region: bool = False
    retrieval_rerank_allowed_aws_regions: str = ""
    # Transport tuning shared by all providers (defaults match the legacy
    # hard-coded retry/timeout policy).
    retrieval_rerank_timeout: float = 30.0
    retrieval_rerank_max_retries: int = 2
    retrieval_rerank_retry_base_delay: float = 1.0
    retrieval_rerank_candidates: int = 100
    retrieval_rerank_top_n: int = 30
    retrieval_rerank_batch_size: int = 100
    retrieval_rerank_max_length: int = 4096

    # --- Intent classification (Spec 001 Phase D; provider-agnostic,
    # mirroring the reranker configuration pattern).  The classifier is
    # GLOBAL: process-wide, startup-validated, never varying by
    # tenant/principal/user/session/KB/message/metadata/message/
    # classifier-response/model-output/tool-output/workflow state.
    # Disabled by default (constitution §18); when disabled, none of
    # these settings is required.  There is NO default model and the
    # model is never derived from chat/visual/embedding/reranker
    # settings.  Canonical providers: openrouter | bedrock (aliases
    # aws_bedrock / aws-bedrock normalize to bedrock; the reranker's
    # cohere alias is NOT accepted here).  No cross-provider or
    # cross-model fallback exists. ---
    intent_classifier_enabled: bool = False
    intent_classifier_provider: str = ""
    intent_classifier_model: str = ""
    intent_classifier_timeout_seconds: float = 10.0
    intent_classifier_max_retries: int = 1
    intent_classifier_max_concurrent_requests: int = 8
    intent_classifier_max_input_chars: int = 2000
    intent_classifier_max_request_bytes: int = 32768
    intent_classifier_prompt_version: str = "1"
    intent_classifier_require_eu_residency: bool = True
    intent_classifier_require_zdr: bool = True
    # Dedicated internal service credential (never reused from another
    # service; secret reference only — never logged).
    intent_classifier_service_auth_token: str = ""
    # OpenRouter-specific (required only when provider=openrouter).
    # The ONLY accepted base URL under required EU residency is the EU
    # regional endpoint; global/US endpoints, HTTP, URL-embedded
    # credentials, and arbitrary proxies are rejected.  The API key is
    # never implicitly taken from any unrelated key setting.
    intent_classifier_openrouter_base_url: str = \
        "https://eu.openrouter.ai/api/v1"
    intent_classifier_openrouter_api_key: Optional[str] = None
    intent_classifier_openrouter_require_parameters: bool = True
    intent_classifier_openrouter_allow_fallbacks: bool = True
    intent_classifier_openrouter_data_collection: str = "deny"
    intent_classifier_openrouter_zdr: bool = True
    # Bedrock-specific (required only when provider=bedrock).  Region
    # resolves setting > AWS_REGION > AWS_DEFAULT_REGION (reranker
    # precedence); credentials come ONLY from the standard AWS chain —
    # no static key settings exist.  EU geographic inference profiles
    # must use the eu. prefix.
    intent_classifier_aws_region: str = "eu-central-1"
    intent_classifier_bedrock_inference_geography: str = "eu"
    # Rate limit (per-caller token bucket, deployment-global).
    intent_classifier_rate_limit_per_minute: int = 120
    # Spec 050 §6.4 / D-21: the router contract v3 (set-valued planes).
    # Off by default: a v3 request answers the typed
    # UNSUPPORTED_PROMPT_VERSION.  v3 has its own timeout budget (v2 and
    # the Phase D classifier keep the settings above unchanged) and its
    # own concurrency and rate lane, selected by the
    # X-Retriva-Classification-Lane: plane-v3 header before the limits.
    intent_classifier_plane_v3_enabled: bool = False
    intent_classifier_plane_v3_timeout_seconds: float = 8.0
    intent_classifier_plane_v3_max_retries: int = 0
    intent_classifier_plane_v3_max_concurrent_requests: int = 4
    intent_classifier_plane_v3_rate_limit_per_minute: int = 60
    # Spec 050 revision 4 (L-5): the v3 body carries the catalog and KB
    # cards, so its lane has its own byte limit.
    intent_classifier_plane_v3_max_request_bytes: int = 65536

    # Hybrid retrieval selection
    enable_hybrid_retrieval_selection: bool = True
    hybrid_rerank_keep_top_m: int = 4
    hybrid_vector_keep_top_l: int = 2

    # Indexing
    indexing_batch_size: int = 100
    max_chunk_chars: int = 2000
    chunk_overlap: int = 200

    # Extension discovery (comma-separated dotted module paths)
    retriva_extensions: str = ""

    # v2 Ingestion Pipeline
    tika_server_url: str = "http://localhost:9998"
    ocrmypdf_enabled: bool = True
    ocrmypdf_language: str = "eng+ita"
    ocrmypdf_deskew: bool = True
    ocrmypdf_rotate_pages: bool = True
    ocrmypdf_force_ocr: bool = True
    # Re-OCR PDFs whose embedded text layer is present but garbled (low
    # quality). Some PDFs ship a corrupt/lossy text layer (e.g. exported from
    # imaging software or a prior bad OCR pass) that Tika still reports as
    # "text", so the scanned heuristic alone never triggers OCR. When enabled,
    # the DETECTING stage samples the embedded text and flags it for re-OCR if
    # its quality score falls below ``ocr_text_quality_threshold``.
    ocr_redo_low_quality: bool = True
    # Fraction (0..1) of sampled tokens that must look like plausible words for
    # the embedded text layer to be considered "good". Below this, the PDF is
    # re-OCR'd. Lower = more permissive (re-OCR less often).
    ocr_text_quality_threshold: float = 0.55
    # Minimum number of characters Tika must return before the quality
    # heuristic runs; below this we defer to the scanned/charsPerPage signal.
    ocr_text_quality_min_chars: int = 200
    v2_primary_parser: str = "docling"
    accelerator_device: str = "cpu"  # cpu, cuda, mps, auto
    # Docling ships with its own built-in OCR engine (PaddleOCR / PP-OCRv*).
    # In Retriva, OCR is performed UPSTREAM by OCRmyPDF (PREPROCESSING stage),
    # so Docling's internal OCR is redundant. Worse, some Docling builds ship
    # an OCR model config that is unavailable at runtime (e.g.
    # "Unsupported configuration: torch.PP-OCRv6.det.small"), which makes
    # ``convert()`` raise and yields zero records. Disabling Docling's OCR
    # avoids both the redundancy and that crash; the (already-OCR'd) text
    # layer is read directly. Set True only if you intentionally rely on
    # Docling's OCR instead of OCRmyPDF.
    docling_do_ocr: bool = False

    # Docling image extraction (enables VLM enrichment of figures/diagrams).
    # When enabled, Docling rasterizes page pictures so they can be persisted
    # to disk and described by the visual model. Disable to save CPU/time on
    # text-only corpora.
    docling_generate_picture_images: bool = True
    # Upscale factor for rasterized images (1.0 = native). Higher values give
    # the VLM more legible figures at the cost of memory/latency.
    docling_images_scale: float = 2.0
    # Skip describing tiny images (icons, bullets, rule lines) that carry no
    # retrievable content. Value is the minimum width*height in pixels.
    docling_min_picture_area_px: int = 64 * 64
    # When a PDF (typically the OCR'd intermediate) exceeds this many pages,
    # the PARSING stage splits it into smaller chunks and parses each
    # separately. This prevents OOM-kills when Docling loads the entire PDF
    # into memory. 0 = never split.
    docling_pdf_split_page_threshold: int = 200
    # Number of pages per chunk when splitting. Each chunk is parsed
    # independently by Docling; records are then merged.
    docling_pdf_split_chunk_size: int = 100

    # OpenAI-compatible API (for Open WebUI)
    openai_api_port: int = 8001

    # Citation metadata limits
    citation_snippet_size: int = 2000
    max_citations: int = 25
    max_chars_per_source: int = 24000
    max_metadata_per_citation: int = 0

    # Legacy Injection API
    ingestion_api_port: int = 8000
    
    # User Interface
    ui_port: int = 3000
    
    # Internal Request Profiler
    enable_internal_profiler: bool = False

    # ── Session Document Processing (chat attachments & artifacts) ───────
    # Attachments are session-scoped, parsed but NEVER ingested into the KB.
    # TTL is in seconds.  The expiration sweeper deletes expired files.
    session_attachment_max_size: int = 50 * 1024 * 1024  # 50 MiB
    session_attachment_ttl_seconds: int = 24 * 3600     # 24h
    session_artifact_ttl_seconds: int = 48 * 3600       # 48h
    # Run the expiration sweeper on API startup (best-effort cleanup).
    session_sweep_on_startup: bool = True

    # ── Persistent conversations (Spec 042; ADR-046) ────────────────────
    # When False (default), the /api/v2/chat-store routes answer 404 and
    # nothing reads or writes the chat schema.  The Gateway's
    # CHAT_HISTORY_ENABLED must be on too.
    chat_history_enabled: bool = False
    # Default retention for new conversations, in days (1..365, D-3).
    chat_history_retention_days: int = 90

    # ── Change sets (Spec 052; ADR-051) ──────────────────────────────────
    # When False (default), the /api/v2/change-sets routes answer 404 and
    # nothing reads or writes the change-set store.
    change_sets_enabled: bool = False
    # The default role before Entra (Spec 052 OP-1): comma-separated
    # permissions granted to every authenticated principal; "*" grants
    # every permission, "<module>:*" a whole module.
    change_sets_default_permissions: str = "*"

    # ── Data views and read-only queries (Spec 053; ADR-052) ─────────────
    # When False (default), the /api/v2/data routes answer 404 and no
    # query runs.  The query role also needs RETRIVA_PG_AGENT_READER_
    # PASSWORD(_FILE); without it the routes answer UNAVAILABLE.  View
    # read permissions use the Spec 052 default role above.
    data_query_enabled: bool = False
    data_query_statement_timeout_ms: int = 5000
    data_query_row_cap: int = 200
    data_query_byte_cap: int = 32 * 1024
    data_query_save_row_cap: int = 50_000

    # ── Generic data writes (Spec 056; ADR-053) ──────────────────────────
    # When False (default), the data.write_sql operation is not
    # registered, the gateway offers no tool and no writer connection is
    # opened.  It also needs RETRIVA_PG_AGENT_WRITER_PASSWORD(_FILE) and
    # DATA_QUERY_ENABLED (writes are described through describe_data).
    # The permission data:WRITE comes from the Spec 052 default role.
    data_write_enabled: bool = False
    data_write_statement_timeout_ms: int = 10_000
    data_write_max_rows_per_item: int = 200
    data_write_max_rows_per_change_set: int = 1_000
    # Spec 061 R-6: an item changing more rows asks for the second,
    # explicit confirmation (deletes and identity columns always do).
    data_write_sensitive_rows: int = 50

    # ── Workspace: sandboxed Python over session files (Spec 053 §7) ─────
    # When False (default), /api/v2/workspace answers 404.  The runner is
    # the separate retriva-workspace container, reachable only from Core
    # on an internal network; without a URL every run is UNAVAILABLE.
    workspace_enabled: bool = False
    workspace_runner_url: str = ""
    workspace_wall_time_s: int = 60
    workspace_cpu_time_s: int = 60
    workspace_memory_mib: int = 1024
    workspace_processes: int = 32
    workspace_output_mib: int = 50
    workspace_input_mib: int = 100

    # ── GraphRAG ─────────────────────────────────────────────────────────
    # When False (default), graph indexing and graph retrieval are completely
    # disabled and the system behaves exactly as before.
    graph_enabled: bool = False
    graph_store_backend: str = "sqlite"  # Phase 1: only "sqlite"
    graph_traversal_max_depth: int = 2
    graph_traversal_max_nodes: int = 50
    graph_traversal_max_edges: int = 100
    graph_context_token_budget: int = 4000
    graph_query_timeout_seconds: float = 5.0
    graph_max_chunks_per_entity: int = 5
    graph_extraction_confidence_threshold: float = 0.5
    graph_default_retrieval_mode: str = "vector"  # vector | graph_local | hybrid

    # ── Asynchronous job queue (Celery + Redis) ──────────────────────────
    # When ``celery_broker_url`` is set (non-empty), the v2 ingestion pipeline
    # dispatches work to a Celery worker instead of using FastAPI
    # BackgroundTasks.  This makes long-running ingestions (e.g. OCRmyPDF on a
    # 1400-page scanned PDF) survive API restarts.  When unset, the system
    # falls back to the original in-memory BackgroundTasks path.
    celery_broker_url: str = ""        # e.g. redis://redis:6379/0
    celery_result_backend: str = ""    # e.g. redis://redis:6379/1
    celery_task_max_retries: int = 3
    # Soft time limit per task in seconds (0 = no limit).  OCR on huge PDFs
    # can take 30+ minutes, so the default is generous.
    celery_task_soft_time_limit: int = 0
    celery_task_time_limit: int = 0
    # Number of worker processes.  Each can consume significant CPU/memory
    # during OCR/Docling.  Defaults to 1 for predictability.
    celery_worker_concurrency: int = 1
    # When True, the worker re-queues a task whose process is killed (SIGKILL /
    # OOM).  Requires ``task_acks_late = True``.
    celery_worker_prefetch_multiplier: int = 1

    # Pydantic Settings
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    def model_post_init(self, __context):
        """Handle API key fallback to OPENROUTER_OPENAI_API_KEY."""
        # Spec 058: a set output ceiling is positive.
        for name in ("chat_max_tokens", "task_max_tokens",
                     "visual_max_tokens"):
            value = getattr(self, name)
            if value is not None and value <= 0:
                raise ValueError(f"{name.upper()} must be a positive "
                                 "integer, or unset for no ceiling")
        # --- Intent classifier (Spec 001 Phase D): selected-provider-
        # only startup validation.  When the classifier is ENABLED,
        # invalid configuration (unknown provider/alias, missing model,
        # non-EU endpoint/region/profile under required residency,
        # disabled ZDR controls, out-of-bounds runtime values) fails
        # startup; when DISABLED nothing is required (constitution
        # §18) and the classifier code never runs.  The classifier is
        # deliberately NOT part of any key fallback above: its API key
        # comes only from INTENT_CLASSIFIER_OPENROUTER_API_KEY and its
        # model only from INTENT_CLASSIFIER_MODEL.
        if self.intent_classifier_enabled:
            from retriva.intent_classification.base import (
                validate_classifier_settings,
            )
            validate_classifier_settings(self)
        if self.openrouter_openai_api_key:
            if not self.embedding_openai_api_key:
                self.embedding_openai_api_key = self.openrouter_openai_api_key
            if not self.chat_openai_api_key:
                self.chat_openai_api_key = self.openrouter_openai_api_key
            if not self.visual_openai_api_key:
                self.visual_openai_api_key = self.openrouter_openai_api_key
            # The rerank key is only meaningful for OpenAI-compatible
            # Cohere-style providers; Bedrock uses the AWS credential chain.
            if not self.retrieval_rerank_api_key and self._rerank_provider_name() != "bedrock":
                self.retrieval_rerank_api_key = self.openrouter_openai_api_key
        # Task LLM falls back to chat LLM when unset.  This MUST happen
        # before the OpenRouter fallback below, otherwise a deployment that
        # uses a different chat provider (with its own CHAT_API_KEY) gets
        # the OpenRouter key paired with the chat base URL → 401.
        if not self.task_base_url:
            self.task_base_url = self.chat_base_url
        if not self.task_model:
            self.task_model = self.chat_model
        if not self.task_openai_api_key:
            self.task_openai_api_key = self.chat_openai_api_key
        # Last-resort: OpenRouter key (e.g. chat provider unset entirely).
        if not self.task_openai_api_key:
            self.task_openai_api_key = self.openrouter_openai_api_key

    def _rerank_provider_name(self) -> str:
        """Normalized rerank provider selection ('' → default 'openrouter')."""
        return (self.retrieval_rerank_provider or "").strip().lower() or "openrouter"

settings = Settings()
