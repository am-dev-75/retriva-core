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
"""Product-guide editions (Spec 051 §5, §6).

Pure: a ``retriva-user-guide`` checkout, the deployment's feature settings
and the release tag go in; a validated, deterministic edition comes out.
No store, network or model is touched.

Source layout: ``<root>/<lang>/<page-id>.md`` with ``lang`` in ``it``,
``en``.  Each page starts with closed YAML front matter between ``---``
lines (``page_id``, ``language``, ``title``, ``applies_to``, ``since``),
followed by Markdown.  A trailing ``## Sources`` (or ``## Fonti``)
section lists where each statement comes from and is stripped from the
edition.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

import yaml

LANGUAGES: Tuple[str, ...] = ("it", "en")
FRONT_MATTER_KEYS = frozenset(
    {"page_id", "language", "title", "applies_to", "since"})
PAGE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
FLAG_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_SOURCES_RE = re.compile(r"^##\s+(?:Sources|Fonti)\s*$", re.MULTILINE)
_TRUTHY = {"1", "true", "yes", "on"}

#: Closed denylist (§5.3): content that must never enter the guide.
DENYLIST: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "email address"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "IP address"),
    (re.compile(r"\blocalhost\b|\b[\w-]+\.(?:local|internal|lan|corp)\b",
                re.IGNORECASE), "internal hostname"),
    (re.compile(r"\bcust_\d+\b"), "customer identifier"),
    (re.compile(r"\b(?:password|passwd|api[_-]?key|secret|token)\s*[:=]",
                re.IGNORECASE), "credential"),
    (re.compile(r"\bsk-[A-Za-z0-9]{8,}"), "credential"),
)

#: §6: the fixed stub for a page whose feature is disabled (OP-4).
STUBS: Dict[str, str] = {
    "it": ("{title}: questa funzione non è attiva in questa installazione. "
           "Rivolgiti al tuo amministratore."),
    "en": ("{title}: this feature is not enabled in this installation. "
           "Ask your administrator."),
}


class EditionError(ValueError):
    """The source tree or the settings do not form a valid edition."""

    def __init__(self, errors: List[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class SourcePage:
    page_id: str
    language: str
    title: str
    applies_to: Tuple[str, ...]
    since: str
    body: str
    path: str


@dataclass(frozen=True)
class BuiltPage:
    page_id: str
    language: str
    title: str
    text: str
    stub: bool

    @property
    def ref(self) -> str:
        """Stable page reference ``<lang>/<page-id>`` across releases."""
        return f"{self.language}/{self.page_id}"


@dataclass(frozen=True)
class Edition:
    guide_version: str
    pages: Tuple[BuiltPage, ...]
    digest: str


def parse_features(text: str) -> Dict[str, bool]:
    """``KEY=VALUE`` lines (a deployment ``.env`` or a flags file).

    Only keys that look like feature flags are kept; values are never
    logged or stored.  ``1``/``true``/``yes``/``on`` are enabled.
    """
    flags: Dict[str, bool] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        if not FLAG_RE.match(key):
            continue
        flags[key] = value.strip().strip("'\"").lower() in _TRUTHY
    return flags


def _split_front_matter(text: str) -> Tuple[Optional[str], str]:
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, text
    return text[4:end], text[end + 5:]


def load_pages(root: Path) -> Tuple[List[SourcePage], List[str]]:
    """Read every ``<lang>/*.md`` page; collect errors instead of raising."""
    pages: List[SourcePage] = []
    errors: List[str] = []
    root = Path(root)
    for lang in LANGUAGES:
        for path in sorted((root / lang).glob("*.md")):
            rel = f"{lang}/{path.name}"
            raw = path.read_text(encoding="utf-8")
            front, body = _split_front_matter(raw)
            if front is None:
                errors.append(f"{rel}: missing front matter")
                continue
            try:
                meta = yaml.safe_load(front) or {}
            except yaml.YAMLError:
                errors.append(f"{rel}: front matter is not valid YAML")
                continue
            if not isinstance(meta, dict):
                errors.append(f"{rel}: front matter must be a mapping")
                continue
            unknown = set(meta) - FRONT_MATTER_KEYS
            missing = FRONT_MATTER_KEYS - set(meta)
            if unknown:
                errors.append(f"{rel}: unknown keys {sorted(unknown)}")
            if missing:
                errors.append(f"{rel}: missing keys {sorted(missing)}")
            if unknown or missing:
                continue
            applies = meta["applies_to"] or []
            if not isinstance(applies, list):
                errors.append(f"{rel}: applies_to must be a list")
                continue
            pages.append(SourcePage(
                page_id=str(meta["page_id"]), language=str(meta["language"]),
                title=str(meta["title"]).strip(),
                applies_to=tuple(str(f) for f in applies),
                since=str(meta["since"]), body=body, path=rel))
    return pages, errors


def validate(pages: Iterable[SourcePage],
             features: Mapping[str, bool]) -> List[str]:
    """§5.1, §5.3 and §6 rules; an empty list means valid."""
    errors: List[str] = []
    seen: Dict[Tuple[str, str], str] = {}
    by_lang: Dict[str, set] = {lang: set() for lang in LANGUAGES}
    for page in pages:
        where = page.path
        if not PAGE_ID_RE.match(page.page_id):
            errors.append(f"{where}: page_id is not [a-z0-9-]")
        if page.path != f"{page.language}/{page.page_id}.md":
            errors.append(f"{where}: path must be "
                          f"<language>/<page_id>.md")
        if page.language not in LANGUAGES:
            errors.append(f"{where}: language must be one of {LANGUAGES}")
        if not page.title:
            errors.append(f"{where}: title is empty")
        if not VERSION_RE.match(page.since):
            errors.append(f"{where}: since must be a release version")
        key = (page.language, page.page_id)
        if key in seen:
            errors.append(f"{where}: duplicate page_id (also {seen[key]})")
        seen[key] = where
        by_lang.setdefault(page.language, set()).add(page.page_id)
        for flag in page.applies_to:
            if not FLAG_RE.match(flag):
                errors.append(f"{where}: malformed flag {flag!r}")
            elif flag not in features:
                errors.append(f"{where}: flag {flag} is not declared in "
                              "the deployment settings")
        if not _strip_sources(page.body).strip():
            errors.append(f"{where}: empty body")
        for pattern, label in DENYLIST:
            if pattern.search(page.title) or pattern.search(page.body):
                errors.append(f"{where}: contains a {label}")
    for lang in LANGUAGES:
        for other in LANGUAGES:
            for page_id in sorted(by_lang.get(lang, set())
                                  - by_lang.get(other, set())):
                errors.append(f"{lang}/{page_id}.md: missing its "
                              f"{other} twin")
    return errors


def _strip_sources(body: str) -> str:
    match = _SOURCES_RE.search(body)
    return body[:match.start()] if match else body


def _built(page: SourcePage, features: Mapping[str, bool]) -> BuiltPage:
    enabled = all(features.get(flag, False) for flag in page.applies_to)
    if enabled:
        text = f"# {page.title}\n\n{_strip_sources(page.body).strip()}\n"
    else:
        text = (f"# {page.title}\n\n"
                f"{STUBS[page.language].format(title=page.title)}\n")
    return BuiltPage(page_id=page.page_id, language=page.language,
                     title=page.title, text=text, stub=not enabled)


def edition_digest(pages: Iterable[BuiltPage]) -> str:
    canonical = sorted([p.language, p.page_id, p.title, p.text, p.stub]
                       for p in pages)
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build_edition(root: Path, features: Mapping[str, bool],
                  guide_version: str) -> Edition:
    """Validate and build; raise :class:`EditionError` with every error."""
    pages, errors = load_pages(Path(root))
    if not VERSION_RE.match(guide_version or ""):
        errors.append(f"guide_version {guide_version!r} is not a release "
                      "version")
    errors.extend(validate(pages, features))
    if not pages and not errors:
        errors.append("the source tree has no pages")
    if errors:
        raise EditionError(errors)
    built = tuple(sorted((_built(p, features) for p in pages),
                         key=lambda b: (b.language, b.page_id)))
    return Edition(guide_version=guide_version, pages=built,
                   digest=edition_digest(built))
