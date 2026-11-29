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

"""Spec 050 Phase 1, task 1.13 (D-27, Constitution §33): the retrieval
query text never reaches the logs; only its length and a 12-character
SHA-256 prefix do."""

from __future__ import annotations

import asyncio
import hashlib
import logging



def test_retrieval_log_carries_no_query_text(monkeypatch, caplog):
    from retriva.ingestion_api.routers import v2_retrieval as vr
    from retriva.ingestion_api.schemas_v2 import RetrievalRequest

    secret = "zyxwq confidential grace policy wording"
    monkeypatch.setattr(vr, "require_kbs_exist", lambda *a, **k: None)

    def boom(*a, **k):
        raise RuntimeError("stop after the receipt log")
    monkeypatch.setattr(vr.CapabilityRegistry, "get", boom, raising=False)
    request = RetrievalRequest(query=secret, kb_ids=["kb1"])
    with caplog.at_level(logging.INFO):
        try:
            asyncio.run(vr.search_documents(request))
        except Exception:  # noqa: BLE001 — the failure path is irrelevant
            pass
    assert "zyxwq" not in caplog.text
    digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()[:12]
    assert f"query_len={len(secret)}" in caplog.text
    assert f"query_sha12={digest}" in caplog.text


