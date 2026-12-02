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

"""
v2 document ingestion endpoints.

Provides a multi-tool, routing-based ingestion pipeline:

    DETECTING → PREPROCESSING → PARSING → NORMALIZATION → CHUNKING → INDEXING

- **DETECTING**:      Tika REST — MIME detection + metadata + scanned-PDF heuristic
- **PREPROCESSING**:   OCRmyPDF — add text layer to scanned PDFs
- **PARSING**:         Docling (or configurable primary parser) — structural extraction
- **NORMALIZATION**:   CanonicalRecord → ParsedDocument + VLM image enrichment
- **CHUNKING**:        DefaultChunker — recursive text splitting
- **INDEXING**:        Qdrant upsert — embed + store
"""

import json as _json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Request, Response, UploadFile, status

from retriva.config import settings
from retriva.domain.models import CanonicalRecord, ParsedDocument
from retriva.indexing.qdrant_store import (
    get_client, upsert_chunks, delete_chunks_by_doc_id,
    delete_chunks_by_metadata, update_payload_by_doc_id, get_collection_name,
    list_documents as list_documents_store,
    count_documents as count_documents_store,
)
from retriva.ingestion.dedup import (
    DeduplicationStore, compute_content_hash, derive_doc_id,
    merge_metadata, merge_source_paths,
)
from qdrant_client.models import Filter, FieldCondition, MatchValue
from retriva.ingestion.normalize import normalize_text
from retriva.ingestion_api.execution import CancellationError, JobStatus
from retriva.ingestion_api.schemas_v2 import DeleteMetadataRequest
from retriva.ingestion_api.metadata_validation import UserMetadataValidationError, validate_user_metadata
from retriva.ingestion_api.deps import require_kb_exists, require_kbs_exist
from retriva.ingestion_api.system_kb import (
    guarded,
    kb_ids_named,
    refuse_if_system_document,
    refuse_if_targets_system_kb,
    system_kb_exclusions,
)
from retriva.ingestion_api.schemas_v2 import (
    DocumentIngestRequestV2,
    IngestResponseV2,
    JobStage,
    DocumentListResponse,
    DocumentCountResponse,
    DocumentResponse,
    DocumentFilterRequest,
    DocumentSearchRequest,
    MediaWikiExportRequestV2,
)
from retriva.logger import get_logger
from retriva.registry import CapabilityRegistry
from retriva.profiler import Profiler
import time

# Import modules to trigger default registrations
import retriva.ingestion.chunker              # noqa: F401 — registers DefaultChunker
import retriva.ingestion.tika_client          # noqa: F401 — registers TikaClient
import retriva.ingestion.ocrmypdf_preprocessor  # noqa: F401 — registers OCRmyPDFPreprocessor
import retriva.ingestion.parser_router        # noqa: F401 — registers parser:default
import retriva.ingestion.docling_parser       # noqa: F401 — registers parser:docling

logger = get_logger(__name__)
router = APIRouter(prefix="/api/v2/documents", tags=["v2-documents"])


class KnowledgeVerificationFailed(RuntimeError):
    """Spec 028: the knowledge/Qdrant visibility evidence could not be
    verified, so the job must not be reported as successful.  The new
    points remain hidden (serving=false) and the prior current version
    (if any) stays visible; reconciliation owns the recovery."""


def _knowledge_fields(submission) -> dict:
    """Additive optional knowledge identifiers for the v2 response
    (Spec 028 §25).  Absent unless knowledge metadata is authoritative."""
    k = getattr(submission, "knowledge", None) or {}
    if not k:
        return {}
    return {
        "document_id": k.get("document_id"),
        "version_id": k.get("version_id"),
        "ingestion_id": k.get("ingestion_id"),
        "sync_state": "registered",
    }


# ---------------------------------------------------------------------------
# Parser-noise filtering (TOC dot-leaders, OCR fragments, etc.)
# ---------------------------------------------------------------------------

# Table-of-contents lines: a run of dot leaders (optionally spaced) followed by
# a page reference, e.g. "3.3 CHECKPOINTS........ A-7" or "C7601.... eiL-124".
_RE_TOC_DOT_LEADER = re.compile(r"\.\s?\.\s?\.\s?\.[\s.]*\S*\s*$")
# A line that is almost entirely dots / dot-leader noise.
_RE_MOSTLY_DOTS = re.compile(r"^[\s.]*\.{4,}[\s.]*\S{0,12}$")


def _is_toc_line(text: str) -> bool:
    """Return True if *text* looks like a single table-of-contents entry.

    TOC lines are dominated by dot leaders ending in a page reference and
    carry no retrievable knowledge. Body paragraphs that merely contain a
    decimal number (e.g. "3.3") are NOT matched because they lack the long
    run of dot leaders.
    """
    stripped = text.strip()
    if not stripped:
        return False
    if _RE_MOSTLY_DOTS.match(stripped):
        return True
    if _RE_TOC_DOT_LEADER.search(stripped):
        return True
    return False


def _is_noise_fragment(text: str, *, is_heading: bool = False) -> bool:
    """Return True if *text* is parser/OCR noise that should be dropped.

    Heuristics (deliberately conservative to avoid discarding real content):
      * empty / whitespace only
      * table-of-contents dot-leader lines
      * fragments with no alphabetic character (rule lines, stray marks)
      * ultra-short single tokens with no spaces (OCR garble like "BANG")

    Headings are exempt from the short/alpha checks because legitimate
    section headers can be terse (e.g. "3.3.1").
    """
    stripped = text.strip()
    if not stripped:
        return True
    if _is_toc_line(stripped):
        return True
    if not is_heading:
        # No alphabetic content at all (e.g. "....", "|---|", "/\\").
        if not any(c.isalpha() for c in stripped):
            return True
        # Extremely short single-token fragments are almost always OCR
        # garble. Anything forming a phrase (has a space) or longer is kept.
        if len(stripped) < 4 and " " not in stripped:
            return True
    return False


# ---------------------------------------------------------------------------
# CanonicalRecord → ParsedDocument conversion
# ---------------------------------------------------------------------------

def records_to_parsed_document(
    records: List[CanonicalRecord],
    source_uri: str,
    metadata: Optional[Dict[str, object]],
    language: str = "en",
    page_title: str = "",
) -> ParsedDocument:
    """Convert a list of ``CanonicalRecord`` objects to a ``ParsedDocument``.

    Groups text/heading/table records into a single content string,
    preserving heading hierarchy as section markers.  Image records
    are included separately for image-chunk creation.

    Args:
        records:    CanonicalRecords from the PARSING stage.
        source_uri: Original document path/URI.
        metadata:   User-provided metadata to propagate.
        language:   Detected language (from Tika or parser).
        page_title: Document title (from Tika metadata or parser).

    Returns:
        A ``ParsedDocument`` ready for the chunker.
    """
    from retriva.domain.models import ImageContext

    text_parts: List[str] = []
    images: list = []
    dropped_noise = 0

    for record in records:
        if record.element_type == "image":
            # Only keep images that carry usable text (a VLM description or a
            # caption). Images with no description AND no caption are pure
            # placeholders that pollute embeddings, so drop them.
            img_text = (record.text or "").strip()
            if not img_text:
                dropped_noise += 1
                continue
            images.append(ImageContext(
                src=record.image_path or record.source_uri,
                alt="",
                caption="",
                surrounding_text=img_text[:200],
                vlm_description=img_text,
            ))
        elif record.element_type == "heading":
            if _is_noise_fragment(record.text, is_heading=True):
                dropped_noise += 1
                continue
            # Preserve headings as markdown-style markers
            level = len(record.heading_path) + 1
            prefix = "#" * min(level, 4)
            text_parts.append(f"{prefix} {record.text}")
        elif record.element_type == "table":
            # Use markdown table if available, otherwise raw text
            table_text = record.table_markdown or record.text
            if _is_noise_fragment(table_text):
                dropped_noise += 1
                continue
            text_parts.append(table_text)
        else:
            if _is_noise_fragment(record.text):
                dropped_noise += 1
                continue
            text_parts.append(record.text)

    if dropped_noise:
        logger.info(
            f"records_to_parsed_document: dropped {dropped_noise} noise/placeholder "
            f"record(s) from '{Path(source_uri).name}'"
        )

    full_text = "\n\n".join(text_parts)

    # Derive title: use explicit page_title, or first heading, or filename
    if not page_title:
        for r in records:
            if (
                r.element_type == "heading"
                and r.text.strip()
                and not _is_noise_fragment(r.text, is_heading=True)
            ):
                page_title = r.text.strip()
                break
        if not page_title:
            page_title = Path(source_uri).stem.replace("_", " ").replace("-", " ").title()

    return ParsedDocument(
        source_path=source_uri,
        canonical_doc_id=source_uri,
        page_title=page_title,
        content_text=full_text,
        language=language,
        images=images,
        user_metadata=metadata,
    )


# ---------------------------------------------------------------------------
# Shared background worker — multi-tool pipeline
# ---------------------------------------------------------------------------

def _cleanup_failed_dedup_record(
    dedup_store: "DeduplicationStore",
    doc_id: Optional[str],
    job_id: str,
    reason: str,
) -> None:
    """Remove the catalog record for a failed/empty ingestion.

    Only acts when ``doc_id`` is set (the upload path creates the record;
    other paths do not). Guarded so cleanup never masks the original failure.
    """
    if not doc_id:
        return
    try:
        removed = (dedup_store.delete_by_doc_id(doc_id)
                  if dedup_store.legacy_sync_enabled() else False)
        if removed:
            logger.info(
                f"failed_ingestion_dedup_record_removed: job={job_id}, "
                f"doc_id={doc_id}, reason={reason}"
            )
    except Exception as cleanup_err:  # pragma: no cover - defensive
        logger.warning(
            f"Job {job_id}: could not remove dedup record for doc_id={doc_id} "
            f"after {reason}: {cleanup_err}"
        )


# ---------------------------------------------------------------------------
# Parsing checkpoint persistence
# ---------------------------------------------------------------------------
#
# For large PDFs that are split into many parts, each part's CanonicalRecord
# list is checkpointed to disk after parsing.  If the worker crashes or is
# OOM-killed before the INDEXING stage, a retry can resume parsing from the
# last completed part instead of re-doing everything from scratch.
#
# Checkpoint layout:
#   {storage_path}/tmp/parse_checkpoints/{job_id}/
#       part_0001.json
#       part_0002.json
#       ...
#       manifest.json   ← {total_parts, content_type, completed: [0,1,...]}

_CHECKPOINT_DIR_NAME = "parse_checkpoints"


def _checkpoint_dir(job_id: str) -> Path:
    """Return the on-disk checkpoint directory for a given job."""
    return Path(settings.storage_path) / "tmp" / _CHECKPOINT_DIR_NAME / job_id


def _save_part_checkpoint(
    job_id: str,
    part_idx: int,
    records: List[CanonicalRecord],
) -> Path:
    """Persist a single part's parsed records to disk as JSON."""
    ckpt_dir = _checkpoint_dir(job_id)
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = ckpt_dir / f"part_{part_idx + 1:04d}.json"
    payload = [r.model_dump() for r in records]
    tmp_path = ckpt_path.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        _json.dump(payload, f)
    os.replace(tmp_path, ckpt_path)  # atomic rename
    return ckpt_path


def _load_part_checkpoint(
    job_id: str,
    part_idx: int,
) -> Optional[List[CanonicalRecord]]:
    """Load a previously checkpointed part, or None if not present/corrupt."""
    ckpt_path = _checkpoint_dir(job_id) / f"part_{part_idx + 1:04d}.json"
    if not ckpt_path.is_file():
        return None
    try:
        with open(ckpt_path, "r", encoding="utf-8") as f:
            payload = _json.load(f)
        return [CanonicalRecord(**item) for item in payload]
    except Exception as e:
        logger.warning(
            f"Job {job_id}: could not load checkpoint part {part_idx + 1} "
            f"({e}) — will re-parse"
        )
        return None


def _load_checkpoint_manifest(job_id: str) -> Optional[dict]:
    """Load the checkpoint manifest, or None if not present."""
    manifest_path = _checkpoint_dir(job_id) / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            return _json.load(f)
    except Exception:
        return None


def _save_checkpoint_manifest(job_id: str, manifest: dict) -> None:
    """Persist the checkpoint manifest (total parts, content_type, completed)."""
    ckpt_dir = _checkpoint_dir(job_id)
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = ckpt_dir / "manifest.json"
    tmp_path = manifest_path.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        _json.dump(manifest, f)
    os.replace(tmp_path, manifest_path)


def _cleanup_checkpoints(job_id: str) -> None:
    """Remove all checkpoint files for a job (called on successful completion)."""
    ckpt_dir = _checkpoint_dir(job_id)
    if ckpt_dir.is_dir():
        shutil.rmtree(ckpt_dir, ignore_errors=True)


def process_document_v2(
    source_uri: str,
    content_type: Optional[str],
    user_metadata: Optional[Dict[str, object]],
    parser_hint: Optional[str],
    job_id: str,
    temp_path: Optional[str] = None,
    doc_id: Optional[str] = None,
    content_hash: Optional[str] = None,
    kb_id: str = "default",
    source_paths: Optional[List[str]] = None,
    content_size: Optional[int] = None,
    ingestion_status: str = "completed",
    created_at: Optional[str] = None,
    _cancel_check: Optional["callable"] = None,
    _on_stage_change: Optional["callable"] = None,
    recorder=None,
    knowledge_context=None,
):
    """Execute the 6-stage v2 ingestion pipeline in a background thread.

    The durable ``recorder`` (Spec 025) is the ONLY progress sink:
    PostgreSQL is the sole authoritative job store for the integrated
    flow.  The recorder implements the legacy-compatible surface
    (start_job / advance_stage / set_stage_detail / complete_job /
    mark_cancelled / fail_job / get_job / is_cancel_requested).  The
    legacy in-memory JobManager fallback was removed by Spec 027.
    """
    if recorder is None:
        raise ValueError(
            "process_document requires a durable recorder (Spec 025); "
            "the legacy in-memory JobManager was retired by Spec 027")
    manager = recorder
    cancel_check = _cancel_check
    if cancel_check is None:  # defensive: never run without a check
        cancel_check = lambda: False

    def _sync_state():
        if _on_stage_change:
            job = manager.get_job(job_id)
            if job:
                _on_stage_change(job.to_dict())

    _sync_state()
    parse_source = temp_path or source_uri
    ocr_temp_path = None
    ocr_cached = False
    dedup_store = DeduplicationStore()

    try:
        registry = CapabilityRegistry()

        manager.advance_stage(job_id, JobStage.DETECTING.value)
        _sync_state()
        tika = registry.get_instance("tika_client")
        if tika.health_check():
            detection = tika.detect(parse_source)
        else:
            from retriva.ingestion.parser_router import DefaultParserRouter
            fallback_router = DefaultParserRouter()
            detected_mime = fallback_router.detect_content_type(source_uri, hint=content_type)
            from retriva.ingestion.tika_client import TikaDetectionResult
            detection = TikaDetectionResult(content_type=detected_mime)
            logger.warning(f"Job {job_id}: Tika unavailable, fallback: {detected_mime}")

        if content_type:
            detection.content_type = content_type
        if not temp_path and not os.path.exists(parse_source):
            raise FileNotFoundError(f"Source not found: {parse_source}")
        if cancel_check():
            raise CancellationError("Job cancelled during detection")
        manager.set_stage_detail(job_id, f"detected {detection.content_type}", 100)
        _sync_state()

        manager.advance_stage(job_id, JobStage.PREPROCESSING.value)
        _sync_state()
        preprocessor = registry.get_instance("ocrmypdf_preprocessor")
        if preprocessor.needs_ocr(detection):
            # Use a deterministic OCR cache path based on content_hash so
            # that retries (e.g. after OOM-kill during Docling) can skip the
            # expensive OCR step.
            ocr_cache_dir = os.path.join(settings.storage_path, "tmp", "ocr_cache")
            os.makedirs(ocr_cache_dir, exist_ok=True)
            hash_hex = (content_hash or "").split(":", 1)[-1] or "unknown"
            ocr_temp_path = os.path.join(ocr_cache_dir, f"{hash_hex}.pdf")

            if os.path.exists(ocr_temp_path) and os.path.getsize(ocr_temp_path) > 0:
                logger.info(
                    f"Job {job_id}: reusing cached OCR output "
                    f"({os.path.getsize(ocr_temp_path)} bytes) — skipping OCRmyPDF"
                )
                ocr_cached = True
                parse_source = ocr_temp_path
            else:
                if preprocessor.preprocess(parse_source, ocr_temp_path, cancel_check):
                    parse_source = ocr_temp_path
        if cancel_check():
            raise CancellationError("Job cancelled during preprocessing")
        manager.set_stage_detail(job_id, "preprocessing complete", 100)
        _sync_state()

        manager.advance_stage(job_id, JobStage.PARSING.value)
        _sync_state()
        if detection.content_type.startswith("image/"):
            parser_key = "v2_image_handler"
            records = [CanonicalRecord(
                document_id=source_uri, element_type="image", text="",
                source_uri=source_uri, parser_name="v2_image_handler",
                image_path=parse_source,
            )]
        else:
            parser_key = f"parser:{parser_hint}" if parser_hint else f"parser:{settings.v2_primary_parser}"
            try:
                parser = registry.get_instance(parser_key)
            except KeyError:
                parser = registry.get_instance("parser:default")

            # ── PDF splitting for large documents ──────────────────────────
            # Docling loads the entire PDF into memory. For large documents
            # (e.g. 1000+ pages after OCR), this causes OOM-kills. Split
            # the PDF into chunks and parse each separately, then merge.
            records: List[CanonicalRecord] = []
            split_chunks = None

            if (
                detection.content_type == "application/pdf"
                and settings.docling_pdf_split_page_threshold > 0
            ):
                try:
                    from retriva.ingestion.pdf_splitter import get_page_count, split_pdf
                    page_count = get_page_count(parse_source)
                    if page_count > settings.docling_pdf_split_page_threshold:
                        logger.info(
                            f"Job {job_id}: PDF has {page_count} pages "
                            f"(threshold={settings.docling_pdf_split_page_threshold}) — "
                            f"splitting into {settings.docling_pdf_split_chunk_size}-page chunks"
                        )
                        split_chunks = split_pdf(
                            parse_source,
                            chunk_size=settings.docling_pdf_split_chunk_size,
                        )
                except Exception as e:
                    logger.warning(
                        f"Job {job_id}: PDF split check failed ({e}) — "
                        f"parsing whole file"
                    )

            if split_chunks:
                # Check for existing checkpoints from a previous (failed)
                # attempt so we can resume parsing from the last completed
                # part instead of re-doing everything.
                manifest = _load_checkpoint_manifest(job_id)
                completed_parts: set[int] = set()
                if manifest is not None:
                    completed_parts = set(manifest.get("completed", []))
                    if completed_parts:
                        logger.info(
                            f"Job {job_id}: resuming chunked parsing — "
                            f"{len(completed_parts)}/{len(split_chunks)} parts "
                            f"already checkpointed"
                        )

                manifest = manifest or {
                    "total_parts": len(split_chunks),
                    "content_type": detection.content_type,
                    "completed": [],
                }
                # Keep manifest in sync if the split count changed
                manifest["total_parts"] = len(split_chunks)

                total_chunks = len(split_chunks)
                for chunk_idx, (chunk_path, start_page, end_page) in enumerate(split_chunks):
                    if cancel_check():
                        raise CancellationError("Cancelled during chunked parsing")

                    # Try to load a checkpoint for this part
                    cached = None
                    if chunk_idx in completed_parts:
                        cached = _load_part_checkpoint(job_id, chunk_idx)
                    if cached is not None:
                        detail = f"chunk {chunk_idx + 1}/{total_chunks} (pages {start_page}-{end_page}) — checkpoint"
                        logger.info(f"Job {job_id}: {detail} ({len(cached)} records)")
                        manager.set_stage_detail(
                            job_id, detail,
                            int(((chunk_idx + 1) / total_chunks) * 100),
                        )
                        _sync_state()
                        records.extend(cached)
                        continue

                    detail = f"parsing chunk {chunk_idx + 1}/{total_chunks} (pages {start_page}-{end_page})"
                    progress = int((chunk_idx / total_chunks) * 100)
                    manager.set_stage_detail(job_id, detail, progress)
                    _sync_state()
                    logger.info(f"Job {job_id}: {detail}")
                    chunk_records = parser.parse(
                        chunk_path, detection.content_type, cancel_check
                    )
                    records.extend(chunk_records)
                    logger.info(
                        f"Job {job_id}: chunk {chunk_idx + 1} produced "
                        f"{len(chunk_records)} records"
                    )

                    # Checkpoint this part's records to disk so a retry
                    # can skip it if the worker dies later.
                    try:
                        _save_part_checkpoint(job_id, chunk_idx, chunk_records)
                        completed_parts.add(chunk_idx)
                        manifest["completed"] = sorted(completed_parts)
                        _save_checkpoint_manifest(job_id, manifest)
                    except Exception as ckpt_err:
                        logger.warning(
                            f"Job {job_id}: failed to checkpoint part "
                            f"{chunk_idx + 1} ({ckpt_err}) — continuing"
                        )
                manager.set_stage_detail(
                    job_id, f"parsed {total_chunks} chunks", 100,
                )
                _sync_state()
                # Clean up chunk files
                from retriva.ingestion.pdf_splitter import cleanup_chunks
                cleanup_chunks(split_chunks)
            else:
                records = parser.parse(parse_source, detection.content_type, cancel_check)

        if cancel_check():
            raise CancellationError("Job cancelled after parsing")
        logger.info(f"Job {job_id}: parser '{parser_key}' produced {len(records)} records")
        manager.set_stage_detail(job_id, f"parsed {len(records)} records", 100)
        _sync_state()

        manager.advance_stage(job_id, JobStage.NORMALIZATION.value)
        _sync_state()
        try:
            vlm = registry.get_instance("vlm_describer")
            described = 0
            for record in records:
                if cancel_check():
                    raise CancellationError("Cancelled during VLM enrichment")
                if record.element_type == "image" and record.image_path:
                    image_file = Path(record.image_path)
                    if image_file.is_file():
                        # Pace successive VLM calls to avoid tripping upstream
                        # rate limits (e.g. OpenRouter/Alibaba 429s) on
                        # image-heavy documents.
                        if described and settings.visual_inter_call_delay > 0:
                            time.sleep(settings.visual_inter_call_delay)
                        description = vlm.describe(image_file)
                        described += 1
                        if description:
                            # Prefer the rich VLM description over any caption
                            # placeholder so the chunk carries real content.
                            record.text = description
        except KeyError:
            # No VLM describer registered (OSS without a vision model). Image
            # records keep their caption text if present, or are dropped later
            # by records_to_parsed_document when they have no usable text.
            pass

        page_title = detection.metadata.get("dc:title", "") or detection.metadata.get("title", "")
        language = detection.language or "en"
        normalized = records_to_parsed_document(records, source_uri, user_metadata, language, page_title)
        # Attach dedup fields to the ParsedDocument so the chunker can propagate them
        normalized.doc_id = doc_id
        normalized.kb_id = kb_id
        normalized.content_hash = content_hash
        normalized.source_paths = source_paths or [source_uri]
        normalized.filename = Path(source_uri).name
        normalized.content_size = content_size
        normalized.ingestion_status = ingestion_status
        normalized.created_at = created_at
        normalized.content_text = normalize_text(normalized.content_text)

        # Spec 028 §3.5: derive per-version point ids from the persisted
        # version ``chunk_id_seed`` (document id + content fingerprint) so
        # a changed-content replacement never reuses the prior version's
        # point ids (tenant-wide unique ``version_chunks.point_id``).
        if knowledge_context is not None:
            _chunk_seed = getattr(knowledge_context, "chunk_id_seed", None)
            if _chunk_seed:
                normalized.chunk_id_seed = _chunk_seed

        if not normalized.content_text.strip() and not normalized.images:
            logger.warning(
                f"Job {job_id}: empty content after normalization "
                f"({len(records)} parsed record(s)) — skipping. "
                f"Removing catalog record so a later retry is not blocked as a duplicate."
            )
            _cleanup_failed_dedup_record(dedup_store, doc_id, job_id, reason="empty_content")
            _cleanup_checkpoints(job_id)
            manager.complete_job(job_id)
            _sync_state()
            return
        if cancel_check():
            raise CancellationError("Job cancelled during normalization")

        manager.advance_stage(job_id, JobStage.CHUNKING.value)
        _sync_state()
        chunks = registry.get_instance("chunker").create_chunks(normalized)
        manager.set_stage_detail(job_id, f"created {len(chunks)} chunks", 100)
        _sync_state()
        if cancel_check():
            raise CancellationError("Job cancelled during chunking")

        # Spec 028: build the expected per-point manifest and record
        # deterministic Qdrant operation intent BEFORE mutating Qdrant.
        visibility_fields = None
        if knowledge_context is not None:
            from retriva.knowledge.pipeline import knowledge_pipeline
            _kp = knowledge_pipeline()
            _kp.record_intent(
                knowledge_context,
                [c.metadata.chunk_id for c in chunks])
            visibility_fields = _kp.visibility_fields(
                knowledge_context, serving=False)

        manager.advance_stage(job_id, JobStage.INDEXING.value)
        _sync_state()
        client = get_client()
        manager.set_stage_detail(job_id, f"indexing {len(chunks)} chunks", 0)
        _sync_state()

        def _indexing_progress(done: int, total: int):
            pct = int((done / total) * 100) if total > 0 else 0
            manager.set_stage_detail(job_id, f"indexing {done}/{total} chunks", pct)
            _sync_state()

        if visibility_fields is not None:
            upsert_chunks(client, chunks, cancel_check=cancel_check, progress_callback=_indexing_progress, visibility_fields=visibility_fields)
        else:
            upsert_chunks(client, chunks, cancel_check=cancel_check, progress_callback=_indexing_progress)
        manager.set_stage_detail(job_id, f"indexed {len(chunks)} chunks", 100)
        _sync_state()

        if knowledge_context is not None:
            from retriva.knowledge.pipeline import knowledge_pipeline
            knowledge_pipeline().mark_applied(knowledge_context)

        # ── GRAPH_INDEXING (optional) ──────────────────────────────────
        # When settings.graph_enabled is True, extract entities and
        # assertions from the document's chunks and write them to the
        # graph store.  Failures are isolated: they do NOT fail the
        # ingestion job or affect the vector index.
        if settings.graph_enabled:
            manager.advance_stage(job_id, JobStage.GRAPH_INDEXING.value)
            _sync_state()
            try:
                from retriva.graph.graph_indexer import GraphIndexer
                graph_indexer = GraphIndexer()
                # Build chunk dicts (as stored in Qdrant payloads) for extraction
                chunk_dicts = []
                for c in chunks:
                    chunk_dicts.append({
                        "chunk_id": c.metadata.chunk_id,
                        "text": c.text,
                        "doc_id": doc_id,
                        "kb_id": kb_id,
                        "source_path": c.metadata.source_path,
                        "page_title": c.metadata.page_title,
                    })
                source_type = detection.content_type if detection else None
                graph_result = graph_indexer.index_document(
                    doc_id=doc_id,
                    kb_id=kb_id,
                    chunks=chunk_dicts,
                    source_type=source_type,
                    user_metadata=user_metadata,
                    cancel_check=cancel_check,
                )
                manager.set_stage_detail(
                    job_id,
                    f"graph: {graph_result.get('entities', 0)} entities, "
                    f"{graph_result.get('assertions', 0)} assertions",
                    100,
                )
                _sync_state()
            except Exception as graph_err:
                logger.warning(
                    f"Job {job_id}: GRAPH_INDEXING failed (non-fatal): {graph_err}"
                )
                manager.set_stage_detail(job_id, f"graph indexing failed: {graph_err}", 100)
                _sync_state()

        # ── EXTENSION HOOK: relational company sync (optional) ─────────
        # Extensions may register a post-indexing hook (capability
        # ``post_ingest_hook``) to persist structured records extracted
        # from the document's chunks.  Used by the CRM Assistant to
        # upsert companies from dept_sales_potential_customer-tagged
        # documents into the relational store.  Failures are isolated:
        # they never fail the ingestion job.
        try:
            _reg = registry  # reuse the pipeline's registry (already loaded)
            if "post_ingest_hook" in _reg.list_capabilities():
                hook_provider = _reg.get("post_ingest_hook")
                hook = getattr(hook_provider, "sync", None) or getattr(
                    hook_provider, "sync_companies_from_document", None
                )
                if hook is not None:
                    hook_result = hook(
                        kb_id=kb_id,
                        collection_name=get_collection_name(),
                        doc_id=doc_id or "",
                        user_metadata=user_metadata,
                        chunk_texts=[c.text for c in chunks],
                    )
                    logger.info(
                        f"post_ingest_hook_completed: job={job_id} "
                        f"result={hook_result}"
                    )
        except Exception as hook_err:
            logger.warning(
                f"Job {job_id}: post_ingest_hook failed (non-fatal): {hook_err}"
            )

        # Finalise the catalog record
        if doc_id:
            try:
                if dedup_store.legacy_sync_enabled():
                    dedup_store.finalize_record(doc_id, chunk_count=len(chunks))
            except KeyError:
                pass  # record may not exist for non-upload paths

        # Spec 028 completion gate: verify manifest + Qdrant visibility,
        # promote the new version in PostgreSQL, activate new points,
        # deactivate prior points.  Job success is blocked until the
        # domain and Qdrant evidence is verified.
        if knowledge_context is not None:
            from retriva.knowledge.pipeline import knowledge_pipeline
            if not knowledge_pipeline().complete(
                    knowledge_context,
                    observed_chunk_count=len(chunks)):
                raise KnowledgeVerificationFailed(
                    "knowledge verification failed; replacement withheld")

        manager.complete_job(job_id)
        _sync_state()
        logger.info(f"new_document_ingestion_started: job={job_id}, doc_id={doc_id}, "
                    f"kb_id={kb_id}, content_hash={content_hash}, source_path={source_uri}, "
                    f"chunks={len(chunks)}, deduplicated=false, metadata_updated=false")

        # Parsing checkpoints are no longer needed once indexing succeeds.
        _cleanup_checkpoints(job_id)

    except CancellationError:
        manager.mark_cancelled(job_id)
        _sync_state()
        # User-initiated cancellation: discard checkpoints so a fresh upload
        # starts clean (the Celery task is not retried on cancellation).
        _cleanup_checkpoints(job_id)
    except KnowledgeVerificationFailed as e:
        # Spec 028: do NOT delete the hidden replacement points (they
        # are serving=false and owned by reconciliation); record the
        # domain failure and fail the job with a sanitized error.
        manager.fail_job(job_id, "KnowledgeVerificationFailed")
        _sync_state()
        logger.error(f"Job {job_id} failed: knowledge verification")
        try:
            from retriva.knowledge.pipeline import knowledge_pipeline
            knowledge_pipeline().fail(
                knowledge_context, "verification_failed")
        except Exception:
            pass
        _cleanup_failed_dedup_record(
            dedup_store, doc_id, job_id, reason="knowledge_verification")
    except Exception as e:
        manager.fail_job(job_id, e.__class__.__name__)
        _sync_state()
        logger.error(f"Job {job_id} failed: {e.__class__.__name__}")
        if knowledge_context is not None:
            try:
                from retriva.knowledge.pipeline import knowledge_pipeline
                knowledge_pipeline().fail(
                    knowledge_context, e.__class__.__name__)
            except Exception:
                pass
        # A failed ingest must not leave behind a catalog record or orphaned
        # Qdrant chunks.  The catalog record would make the next upload of
        # the same file be treated as an already-ingested duplicate and skip
        # processing.  Orphaned chunks would make the document appear
        # "completed" in the UI even though indexing was incomplete.
        _cleanup_failed_dedup_record(dedup_store, doc_id, job_id, reason="exception")
        if doc_id:
            try:
                client = get_client()
                delete_chunks_by_doc_id(client, doc_id)
                logger.info(
                    f"failed_ingestion_chunks_removed: job={job_id}, "
                    f"doc_id={doc_id}"
                )
            except Exception as cleanup_err:
                logger.warning(
                    f"Job {job_id}: failed to clean up orphaned chunks "
                    f"for doc_id={doc_id} ({cleanup_err})"
                )
    finally:
        # Only clean up the temp file on successful completion.
        # On failure, keep it so Celery retries can reuse it.
        try:
            job = manager.get_job(job_id)
            if temp_path and job and job.status == JobStatus.COMPLETED:
                from retriva.ingestion_api.upload_temp import UploadTempFile
                UploadTempFile.cleanup(
                    temp_path,
                    root=os.path.join(settings.storage_path, "tmp"))
        except Exception:
            pass
        # Don't delete cached OCR output on failure — it may be reused on
        # retry.  Only delete on successful completion.
        if ocr_temp_path and os.path.exists(ocr_temp_path) and not ocr_cached:
            try:
                job = manager.get_job(job_id)
                if job and job.status == JobStatus.COMPLETED:
                    os.remove(ocr_temp_path)
            except Exception:
                pass
        # Remove transient image files extracted by the parser for VLM
        # enrichment; they have served their purpose once chunks are built.
        for _rec in locals().get("records", []) or []:
            try:
                img_path = getattr(_rec, "image_path", None)
                if (
                    img_path
                    and "retriva_docling_images" in img_path
                    and os.path.exists(img_path)
                ):
                    os.remove(img_path)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
from fastapi import Query, Request

def _parse_and_validate_metadata(user_metadata_filter: Optional[str], request: Request) -> Optional[dict]:
    parsed = {}
    if user_metadata_filter:
        try:
            parsed = _json.loads(user_metadata_filter)
        except _json.JSONDecodeError:
            raise HTTPException(
                status_code=422,
                detail=[{"field": "user_metadata_filter", "msg": "Invalid JSON"}],
            )
            
    for key, value in request.query_params.items():
        if key.startswith("metadata."):
            metadata_key = key[len("metadata."):]
            parsed[metadata_key] = value
            
    if not parsed:
        return None
        
    try:
        validate_user_metadata(parsed)
    except UserMetadataValidationError as e:
        raise HTTPException(status_code=422, detail=e.details)
        
    return parsed

@router.get("", response_model=DocumentListResponse)
async def list_documents(
    request: Request,
    user_metadata_filter: Optional[str] = Query(None, description="JSON-encoded user metadata filter")
):
    """List unique documents from the vector store, optionally filtered by user_metadata."""
    parsed_filter = _parse_and_validate_metadata(user_metadata_filter, request)
    
    try:
        client = get_client()
        docs = list_documents_store(client, metadata_filter=parsed_filter)
        
        return DocumentListResponse(
            documents=[DocumentResponse(**d) for d in docs],
            total=len(docs)
        )
    except Exception as e:
        logger.error(f"Error listing documents: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.post("/filter", response_model=DocumentListResponse)
async def list_documents_filtered(
    payload: DocumentFilterRequest
):
    """List unique documents from the vector store using a POST filter body."""
    metadata = {}
    if payload.metadata_filter and payload.metadata_filter.user_metadata:
        metadata = payload.metadata_filter.user_metadata
    
    # Validate metadata if present
    if metadata:
        try:
            validate_user_metadata(metadata)
        except UserMetadataValidationError as e:
            raise HTTPException(status_code=422, detail=e.details)

    try:
        client = get_client()
        docs = list_documents_store(client, metadata_filter=metadata)
        
        return DocumentListResponse(
            documents=[DocumentResponse(**d) for d in docs],
            total=len(docs)
        )
    except Exception as e:
        logger.error(f"Error filtering documents: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.get("/count", response_model=DocumentCountResponse)
async def count_documents(
    request: Request,
    user_metadata_filter: Optional[str] = Query(None, description="JSON-encoded user metadata filter")
):
    """Count unique documents in the vector store, optionally filtered by user_metadata."""
    parsed_filter = _parse_and_validate_metadata(user_metadata_filter, request)
    
    try:
        client = get_client()
        count = count_documents_store(client, metadata_filter=parsed_filter)
        return DocumentCountResponse(count=count)
    except Exception as e:
        logger.error(f"Error counting documents: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.get("/{doc_id}", response_model=DocumentResponse)
async def get_document(doc_id: str):
    """Get a specific document by ID."""
    try:
        client = get_client()
        docs = list_documents_store(client, doc_id=doc_id)
        if not docs:
            raise HTTPException(status_code=404, detail="Document not found")
        return DocumentResponse(**docs[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting document {doc_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.post("/search", response_model=DocumentListResponse)
async def search_documents_v2(request: DocumentSearchRequest):
    """
    Search for unique documents based on semantic query and metadata filters.
    Returns document-level results with match reasons.
    """
    # KB enforcement (SDD): every kb_id must exist; empty list → "all KBs"
    # (existing semantics preserved).
    require_kbs_exist(request.kb_ids, allow_empty=True)
    start_time = time.time()
    
    try:
        # Start profiler for structured logging and request_id propagation
        profiler = Profiler.start_request()
        
        logger.info(
            f"[{profiler.request_id}] document_search_requested: query='{request.query[:50]}...', "
            f"mode={request.metadata_filter_mode}, "
            f"filters_count={len(request.metadata_filters)}, "
            f"is_discovery={request.is_discovery}"
        )
        if request.is_discovery:
            logger.debug(
                f"[{profiler.request_id}] discovery mode: metadata_filter_mode is ignored "
                f"(tags are always applied as strict filters)"
            )
        
        client = get_client()
        filters = [f.model_dump() for f in request.metadata_filters]
        
        from retriva.indexing.qdrant_store import search_documents
        docs = search_documents(
            client=client,
            query=request.query,
            limit=request.limit,
            metadata_filters=filters,
            metadata_filter_mode=request.metadata_filter_mode.value,
            kb_ids=request.kb_ids,
            is_discovery=request.is_discovery,
            case_sensitive=request.case_sensitive
        )
        
        duration_ms = int((time.time() - start_time) * 1000)
        profiler.mark_phase("document_search_finished")
        profiler.finalize()
        
        logger.info(
            f"[{profiler.request_id}] document_search_completed: results={len(docs)}, "
            f"duration_ms={duration_ms}"
        )
        
        return DocumentListResponse(
            documents=[DocumentResponse(**d) for d in docs],
            total=len(docs)
        )
    except Exception as e:
        import traceback
        error_msg = f"{e}\n{traceback.format_exc()}"
        logger.error(f"Error searching documents: {error_msg}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=error_msg,
        )



@router.post(
    "",
    response_model=IngestResponseV2,
    status_code=status.HTTP_202_ACCEPTED,
)
@guarded
async def ingest_document_v2(
    payload: DocumentIngestRequestV2,
    background_tasks: BackgroundTasks,
    request: Request,
) -> IngestResponseV2:
    """Generic multi-parser ingestion (JSON body with ``source_uri``)."""
    # Spec 051: never into the system product-guide KB, by kb_id or by
    # user_metadata.kb_ids.
    refuse_if_targets_system_kb(
        "documents.ingest", kb_ids_named(payload.kb_id, payload.user_metadata))
    # KB enforcement (SDD): unknown kb_id → 404 before any work is scheduled.
    require_kb_exists(payload.kb_id)
    logger.debug(f"v2 ingest request: source_uri={payload.source_uri} kb_id={payload.kb_id}")

    # Durable submission (Spec 025): PostgreSQL is the authoritative
    # job store; the tenant is resolved server-side (trust model),
    # never from ordinary request input.
    from retriva.ingestion_api.durable_jobs import (
        resolve_request_tenant,
        submit_document_job,
    )
    tenant_id = resolve_request_tenant(request)
    submission = submit_document_job(
        tenant_id=tenant_id,
        source_uri=payload.source_uri,
        content_type=payload.content_type,
        user_metadata=payload.user_metadata,
        parser_hint=payload.parser_hint,
        kb_id=payload.kb_id,
        background_tasks=background_tasks)

    return IngestResponseV2(
        status="accepted",
        message="Document accepted for processing",
        job_id=submission.job.id,
        **_knowledge_fields(submission),
    )


@router.post(
    "/mediawiki",
    response_model=IngestResponseV2,
    status_code=status.HTTP_202_ACCEPTED,
)
@guarded
async def ingest_mediawiki_export_v2(
    payload: MediaWikiExportRequestV2,
    background_tasks: BackgroundTasks,
    request: Request,
) -> IngestResponseV2:
    """Ingest a MediaWiki XML export directory with per-page granularity.

    Accepts a local ``staged_dir`` path containing XML export files and
    optional ``assets/`` subdirectories. Each wiki page is processed as
    a separate document with content-hash deduplication.
    """
    refuse_if_targets_system_kb(
        "documents.mediawiki",
        kb_ids_named(payload.kb_id, payload.user_metadata))
    require_kb_exists(payload.kb_id)
    logger.info(
        f"v2 MediaWiki export request: staged_dir={payload.staged_dir} "
        f"kb_id={payload.kb_id}"
    )

    # Durable submission (Spec 025): PostgreSQL is the authoritative
    # job store; the tenant is resolved server-side (trust model).
    from retriva.ingestion_api.durable_jobs import (
        resolve_request_tenant,
        submit_mediawiki_job,
    )
    tenant_id = resolve_request_tenant(request)
    submission = submit_mediawiki_job(
        tenant_id=tenant_id,
        staged_dir=payload.staged_dir,
        user_metadata=payload.user_metadata,
        kb_id=payload.kb_id,
        background_tasks=background_tasks)

    return IngestResponseV2(
        status="accepted",
        message="MediaWiki export accepted for processing",
        job_id=submission.job.id,
    )


@router.post(
    "/upload",
    response_model=IngestResponseV2,
    status_code=status.HTTP_202_ACCEPTED,
)
@guarded
async def upload_document_v2(
    background_tasks: BackgroundTasks,
    request: Request,
    file: UploadFile = File(...),
    source_path: str = Form(...),
    content_type: str = Form(None),
    user_metadata: str = Form(None),
    kb_id: str = Form("default"),
    force: bool = Form(False),
) -> IngestResponseV2:
    """Multipart file upload with content-hash deduplication.

    On first upload: full 6-stage pipeline, returns status='accepted'.
    On duplicate (same kb_id + SHA-256): merges metadata/paths, patches
    Qdrant payloads, returns status='already_exists' or 'metadata_updated'.

    When ``force=True``: removes any existing dedup record for this content
    hash and re-ingests the file from scratch.  Use this to recover from
    interrupted ingestions (e.g. worker crash, OOM-kill) that leave a stale
    catalog entry blocking re-upload.
    """
    # KB enforcement (SDD): unknown kb_id → 404 before any I/O.
    # When the Gateway does not send a top-level ``kb_id`` Form field
    # (default ``"default"``), resolve it from ``user_metadata.kb_ids``
    # — the first KB in the list is used as the primary dedup namespace.
    require_kb_exists(kb_id)
    # -- 1. Parse metadata --------------------------------------------------
    parsed_metadata = None
    if user_metadata:
        try:
            parsed_metadata = _json.loads(user_metadata)
        except _json.JSONDecodeError:
            raise HTTPException(status_code=422, detail=[{"field": "user_metadata", "msg": "Invalid JSON"}])
        try:
            validate_user_metadata(parsed_metadata)
        except UserMetadataValidationError as e:
            raise HTTPException(status_code=422, detail=e.details)

    # Spec 051: never into the system product-guide KB, by the Form kb_id
    # or by user_metadata.kb_ids (checked before any resolution or I/O).
    refuse_if_targets_system_kb(
        "documents.upload", kb_ids_named(kb_id, parsed_metadata))

    # Resolve kb_id from user_metadata.kb_ids when the Form field is the
    # default and metadata carries an explicit KB list.
    if kb_id == "default" and parsed_metadata:
        meta_kb_ids = parsed_metadata.get("kb_ids")
        if isinstance(meta_kb_ids, list) and meta_kb_ids:
            kb_id = meta_kb_ids[0]
            require_kb_exists(kb_id)
        elif isinstance(meta_kb_ids, str) and meta_kb_ids:
            kb_id = meta_kb_ids
            require_kb_exists(kb_id)

    # -- 2. Read bytes + compute hash BEFORE saving to temp -----------------
    file_bytes = await file.read()
    content_hash = compute_content_hash(file_bytes)
    hex_digest = content_hash.split(":", 1)[1]  # strip "sha256:"
    doc_id = derive_doc_id(kb_id, hex_digest)
    content_size = len(file_bytes)
    filename = file.filename or Path(source_path).name

    logger.info(
        f"file_hash_computed: kb_id={kb_id}, doc_id={doc_id}, "
        f"content_hash={content_hash}, source_path={source_path}, "
        f"filename={filename}, size={content_size}"
    )

    # -- 3. Dedup lookup ----------------------------------------------------
    dedup_store = DeduplicationStore()
    existing = dedup_store.get_by_hash(kb_id, content_hash, collection_name=get_collection_name())

    # Treat records from interrupted ingestions as stale: a "pending" record
    # with zero chunks means the worker never completed (crash, OOM, restart).
    # These should not block re-upload.
    is_stale = (
        existing is not None
        and existing.ingestion_status == "pending"
        and existing.chunk_count == 0
    )

    if force and existing is not None:
        # User explicitly requested re-ingestion.  Remove the old catalog
        # record and any orphaned Qdrant chunks so the file is processed
        # from scratch.
        logger.info(
            f"force_reingest: removing dedup record doc_id={existing.doc_id}, "
            f"kb_id={kb_id}, content_hash={content_hash}"
        )
        if dedup_store.legacy_sync_enabled():
            dedup_store.delete_by_doc_id(existing.doc_id)
        try:
            client = get_client()
            delete_chunks_by_doc_id(client, existing.doc_id)
        except Exception as cleanup_err:
            logger.warning(f"force_reingest: Qdrant cleanup failed ({cleanup_err})")
        existing = None
    elif is_stale:
        logger.info(
            f"stale_dedup_record_detected: doc_id={existing.doc_id}, "
            f"kb_id={kb_id}, content_hash={content_hash} — "
            f"removing and re-ingesting"
        )
        if dedup_store.legacy_sync_enabled():
            dedup_store.delete_by_doc_id(existing.doc_id)
        existing = None

    if existing is not None:
        # ── Duplicate path ──────────────────────────────────────────────────
        logger.info(
            f"duplicate_document_detected: doc_id={doc_id}, kb_id={kb_id}, "
            f"content_hash={content_hash}, source_path={source_path}, "
            f"deduplicated=true"
        )

        merged_meta, meta_changed = merge_metadata(
            existing.user_metadata, parsed_metadata, doc_id, kb_id
        )
        merged_paths, paths_changed = merge_source_paths(
            existing.source_paths, source_path, doc_id, kb_id
        )
        any_changed = meta_changed or paths_changed

        if any_changed:
            if dedup_store.legacy_sync_enabled():
                dedup_store.update_record(
                    doc_id=doc_id,
                    merged_metadata=merged_meta,
                    merged_source_paths=merged_paths,
                )
            # Patch Qdrant payloads (no re-embedding)
            from datetime import datetime, timezone
            now_iso = datetime.now(timezone.utc).isoformat()
            client = get_client()
            update_payload_by_doc_id(client, doc_id, {
                "user_metadata": merged_meta,
                "source_paths": merged_paths,
                "content_hash": content_hash,
                "content_hash_algorithm": "sha256",
                "metadata_updated_at": now_iso,
            })
            logger.info(
                f"duplicate_document_ingestion_skipped: doc_id={doc_id}, kb_id={kb_id}, "
                f"content_hash={content_hash}, source_path={source_path}, "
                f"deduplicated=true, metadata_updated=true"
            )
            return IngestResponseV2(
                status="metadata_updated",
                message="Document already exists; metadata and source paths were updated.",
                doc_id=doc_id,
                content_hash=content_hash,
                deduplicated=True,
                chunks_reused=True,
                metadata_updated=True,
            )
        else:
            logger.info(
                f"duplicate_document_ingestion_skipped: doc_id={doc_id}, kb_id={kb_id}, "
                f"content_hash={content_hash}, source_path={source_path}, "
                f"deduplicated=true, metadata_updated=false"
            )
            return IngestResponseV2(
                status="already_exists",
                message="Document already exists in this knowledge base.",
                doc_id=doc_id,
                content_hash=content_hash,
                deduplicated=True,
                chunks_reused=True,
                metadata_updated=False,
            )

    # ── New document path ───────────────────────────────────────────────────
    from retriva.domain.models import DocRecord
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()

    record = DocRecord(
        doc_id=doc_id,
        kb_id=kb_id,
        collection_name=get_collection_name(),
        content_hash=content_hash,
        content_size=content_size,
        mime_type=content_type,
        filename=filename,
        source_paths=[source_path],
        user_metadata=parsed_metadata,
        ingestion_status="pending",
        created_at=now_iso,
        updated_at=now_iso,
    )
    if dedup_store.legacy_sync_enabled():
        dedup_store.create_record(record)

    # Save bytes to temp file in the SHARED storage volume so the Celery
    # worker (separate container) can access it.  Using /tmp would make the
    # file invisible to the worker.  Spec 030 / ADR-035: the file is
    # owned by an explicit UploadTempFile guard until ownership transfers
    # to the durable job/worker.
    from retriva.ingestion_api.upload_temp import UploadTempFile
    suffix = os.path.splitext(filename)[1] or ""
    tmp_dir = os.path.join(settings.storage_path, "tmp")
    temp = UploadTempFile.create(file_bytes, suffix=suffix, root=tmp_dir)
    temp_path = temp.path

    task_payload = dict(
        source_uri=source_path,
        content_type=content_type,
        user_metadata=parsed_metadata,
        parser_hint=None,
        temp_path=temp_path,
        doc_id=doc_id,
        content_hash=content_hash,
        kb_id=kb_id,
        source_paths=[source_path],
        content_size=content_size,
        ingestion_status="completed",
        created_at=record.created_at,
    )

    # Durable submission (Spec 025): PostgreSQL is the authoritative
    # job store; the tenant is resolved server-side (trust model).
    from retriva.ingestion_api.durable_jobs import (
        resolve_request_tenant,
        submit_upload_job,
    )
    tenant_id = resolve_request_tenant(request)
    try:
        submission = submit_upload_job(
            tenant_id=tenant_id,
            source_path=source_path,
            content_type=content_type,
            user_metadata=parsed_metadata,
            parser_hint=None,
            temp_path=temp_path,
            doc_id=doc_id,
            content_hash=content_hash,
            kb_id=kb_id,
            source_paths=[source_path],
            content_size=content_size,
            ingestion_status="completed",
            created_at=record.created_at,
            background_tasks=background_tasks)
    except Exception:
        # Conflict / submission failure / validation: the request handler
        # still owns the temp file — clean it exactly once, then surface
        # the error (IdempotencyConflictError maps to HTTP 409 at the app
        # boundary).
        temp.release()
        raise

    if not submission.created:
        # Idempotent reuse (same key + same v2upload-input/1 identity):
        # this request's temp file is not needed by the original job.
        temp.release()
        logger.info(
            f"idempotent_upload_reuse: doc_id={doc_id}, kb_id={kb_id}, "
            f"job_id={submission.job.id}")
        return IngestResponseV2(
            status="accepted",
            message="Identical upload already accepted; existing job reused.",
            job_id=submission.job.id,
            doc_id=doc_id,
            content_hash=content_hash,
            deduplicated=True,
            chunks_reused=True,
            metadata_updated=False,
            **_knowledge_fields(submission),
        )

    # New durable job: ownership of the temp file transfers to the worker
    # / local executor, which cleans it up on terminal completion.
    temp.transfer()

    logger.info(
        f"new_document_ingestion_started: doc_id={doc_id}, kb_id={kb_id}, "
        f"content_hash={content_hash}, source_path={source_path}, "
        f"deduplicated=false, metadata_updated=false"
    )
    return IngestResponseV2(
        status="accepted",
        message=f"File '{filename}' accepted for processing.",
        job_id=submission.job.id,
        doc_id=doc_id,
        content_hash=content_hash,
        deduplicated=False,
        chunks_reused=False,
        metadata_updated=False,
        **_knowledge_fields(submission),
    )


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
@guarded
async def delete_document_v2(doc_id: str):
    """
    Delete a document and all its chunks from the vector store (v2).
    
    This endpoint is idempotent. If the document does not exist, it logs 
    an informative message and returns 204 No Content.
    """
    logger.debug(f"Received request to delete document (v2): {doc_id}")
    # Spec 051: a document of the system product-guide KB is read-only.
    # Checked outside the best-effort try below, so the refusal is never
    # swallowed into a 204.
    refuse_if_system_document("documents.delete", doc_id)
    client = get_client()
    
    try:
        # Check if any chunks exist for this doc_id
        hits, _ = client.scroll(
            collection_name=get_collection_name(),
            scroll_filter=Filter(
                must=[
                    FieldCondition(
                        key="doc_id",
                        match=MatchValue(value=doc_id),
                    )
                ]
            ),
            limit=1,
            with_payload=False,
            with_vectors=False
        )
        
        if not hits:
            logger.info(f"document not present; skipping doc_id={doc_id} (v2)")
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        delete_chunks_by_doc_id(client, doc_id)
        logger.info(f"retriva_deleted doc_id={doc_id} (v2)")

        # Graph cleanup (non-fatal if graph is disabled or fails)
        try:
            from retriva.config import settings
            if settings.graph_enabled:
                from retriva.graph.graph_indexer import GraphIndexer
                GraphIndexer().delete_document(doc_id)
        except Exception as graph_err:
            logger.warning(f"Graph cleanup failed for doc_id={doc_id}: {graph_err}")

        return Response(status_code=status.HTTP_204_NO_CONTENT)
        
    except Exception as e:
        logger.error(f"Error during document deletion (v2) for {doc_id}: {e}")
        return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/metadata/filter", status_code=status.HTTP_204_NO_CONTENT)
@guarded
async def delete_documents_by_metadata_v2(request: DeleteMetadataRequest):
    """
    Delete all chunks from the vector store that match the given user_metadata filter (v2).
    """
    logger.debug(f"Received request to delete chunks by metadata (v2): {request.user_metadata_filter}")
    # Spec 051: a filter that names the system product-guide KB is refused,
    # and any other filter never deletes its chunks (must_not exclusion).
    refuse_if_targets_system_kb(
        "documents.delete_by_metadata",
        kb_ids_named(None, request.user_metadata_filter))
    client = get_client()
    
    try:
        delete_chunks_by_metadata(client, request.user_metadata_filter,
                                  must_not=system_kb_exclusions())
        logger.info(f"retriva_deleted chunks by metadata (v2): {request.user_metadata_filter}")

        # Graph cleanup for metadata-based deletion is not straightforward
        # (requires mapping metadata → doc_ids).  Document-level deletion
        # handles graph cleanup per-doc.  This is documented as a known
        # limitation in Phase 1.

        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except Exception as e:
        logger.error(f"Error during chunk deletion by metadata (v2) {request.user_metadata_filter}: {e}")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
