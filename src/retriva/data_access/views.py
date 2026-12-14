# SPDX-License-Identifier: Apache-2.0
"""Data-view declarations and the in-process catalog (Spec 053 §5).

A module declares each view it makes readable to the assistant: a
catalog name ``<module>.<view>``, the SQL schema and view name that its
own migration created, a plain-language description, the model-visible
columns, the keys, up to three examples, the read permission and a
version.  The catalog is filled from the module's extension hook
(``register_data_views()``) and validated against PostgreSQL at
start-up (:mod:`retriva.data_access.validation`); only valid views are
ever offered or queried.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

_CATALOG_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}\.[a-z][a-z0-9_]{1,62}$")
_SQL_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_VIEW_SCHEMA_RE = re.compile(r"^views_[a-z][a-z0-9_]{0,55}$")
_PERMISSION_RE = re.compile(r"^[a-z][A-Za-z0-9_.:-]{1,80}$")

#: The single source this pack implements (spec §5.4).
SOURCE_CORE_PG = "core_pg"


@dataclass(frozen=True)
class ViewColumn:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class ViewExample:
    question: str
    sql: str


@dataclass(frozen=True)
class ViewDeclaration:
    name: str
    sql_schema: str
    sql_view: str
    description: str
    columns: Tuple[ViewColumn, ...]
    keys: Tuple[str, ...] = ()
    examples: Tuple[ViewExample, ...] = ()
    read_permission: str = "data.read"
    version: int = 1
    module: str = ""
    source: str = SOURCE_CORE_PG

    def __post_init__(self) -> None:
        if not _CATALOG_NAME_RE.match(self.name):
            raise ValueError(f"invalid catalog view name {self.name!r} "
                             "(expected '<module>.<view>')")
        if not _VIEW_SCHEMA_RE.match(self.sql_schema):
            raise ValueError(f"view {self.name}: SQL schema must be "
                             f"'views_<module>', got {self.sql_schema!r}")
        if not _SQL_IDENT_RE.match(self.sql_view):
            raise ValueError(f"view {self.name}: invalid SQL view name")
        if not self.description.strip():
            raise ValueError(f"view {self.name}: description required")
        if not self.columns:
            raise ValueError(f"view {self.name}: at least one column")
        names = [c.name for c in self.columns]
        if len(set(names)) != len(names):
            raise ValueError(f"view {self.name}: duplicate column names")
        for col in self.columns:
            if not _SQL_IDENT_RE.match(col.name):
                raise ValueError(
                    f"view {self.name}: invalid column {col.name!r}")
            if not col.description.strip():
                raise ValueError(
                    f"view {self.name}: column {col.name} needs a "
                    "description")
        unknown_keys = set(self.keys) - set(names)
        if unknown_keys:
            raise ValueError(f"view {self.name}: keys not among columns: "
                             f"{sorted(unknown_keys)}")
        if len(self.examples) > 3:
            raise ValueError(f"view {self.name}: at most three examples")
        if not _PERMISSION_RE.match(self.read_permission):
            raise ValueError(f"view {self.name}: invalid read permission")
        if self.version < 1:
            raise ValueError(f"view {self.name}: version must be >= 1")
        if self.source != SOURCE_CORE_PG:
            raise ValueError(f"view {self.name}: unsupported source "
                             f"{self.source!r}")

    @property
    def module_prefix(self) -> str:
        return self.name.split(".", 1)[0]

    def summary(self) -> Dict[str, str]:
        return {"name": self.name, "description": self.description}

    def detail(self) -> Dict:
        return {
            "name": self.name,
            "description": self.description,
            "columns": [asdict(c) for c in self.columns],
            "keys": list(self.keys),
            "examples": [asdict(e) for e in self.examples],
            "version": self.version,
        }


@dataclass
class _Catalog:
    declared: Dict[str, ViewDeclaration] = field(default_factory=dict)
    #: name -> reason, filled by start-up validation.
    invalid: Dict[str, str] = field(default_factory=dict)
    validated: bool = False


_lock = threading.Lock()
_catalog = _Catalog()


def register_view(declaration: ViewDeclaration) -> bool:
    """Register one view (idempotent for an identical declaration).
    Returns ``True`` when newly added.  A different declaration under
    an existing name is refused."""
    with _lock:
        current = _catalog.declared.get(declaration.name)
        if current is not None:
            if current != declaration:
                raise ValueError(
                    f"view {declaration.name} already registered with a "
                    "different declaration")
            return False
        _catalog.declared[declaration.name] = declaration
        _catalog.validated = False
        return True


def register_views(declarations: Sequence[ViewDeclaration]) -> int:
    return sum(1 for d in declarations if register_view(d))


def declared_views() -> List[ViewDeclaration]:
    with _lock:
        return [(_catalog.declared[n]) for n in sorted(_catalog.declared)]


def set_validation_result(invalid: Dict[str, str]) -> None:
    with _lock:
        _catalog.invalid = dict(invalid)
        _catalog.validated = True


def is_validated() -> bool:
    with _lock:
        return _catalog.validated


def invalid_views() -> Dict[str, str]:
    with _lock:
        return dict(_catalog.invalid)


def valid_views() -> List[ViewDeclaration]:
    """Declared views that passed start-up validation (none before
    validation has run: the catalog fails closed)."""
    with _lock:
        if not _catalog.validated:
            return []
        return [_catalog.declared[n] for n in sorted(_catalog.declared)
                if n not in _catalog.invalid]


def get_valid_view(name: str) -> Optional[ViewDeclaration]:
    for view in valid_views():
        if view.name == name:
            return view
    return None


def catalog_digest(views: Optional[Sequence[ViewDeclaration]] = None) -> str:
    """SHA-256 over the names, versions and columns of the views
    (changes whenever any view changes; spec §5.1, A-3)."""
    items = views if views is not None else valid_views()
    material = [
        {"name": v.name, "version": v.version,
         "columns": [c.name for c in v.columns]}
        for v in sorted(items, key=lambda v: v.name)
    ]
    return hashlib.sha256(json.dumps(
        material, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


#: Module prefix -> function(core tenant) -> the tenant its views'
#: rows live under.  A module whose data is keyed by its own tenant
#: (the CRM Assistant) registers one; without it the request's Core
#: tenant applies.
_tenant_resolvers: Dict[str, Callable[[str], str]] = {}


def register_tenant_resolver(module: str,
                             resolver: Callable[[str], str]) -> None:
    """Declare the tenant a module's views are read in.  The resolver
    gets the request's Core tenant and returns the module's tenant; it
    must be the same tenant the module's own tools read with."""
    if not module or "." in module:
        raise ValueError(f"invalid module prefix {module!r}")
    with _lock:
        _tenant_resolvers[module] = resolver


def tenant_resolver(module: str) -> Optional[Callable[[str], str]]:
    with _lock:
        return _tenant_resolvers.get(module)


def reset_catalog_for_tests() -> None:
    with _lock:
        _catalog.declared.clear()
        _catalog.invalid.clear()
        _catalog.validated = False
        _tenant_resolvers.clear()
