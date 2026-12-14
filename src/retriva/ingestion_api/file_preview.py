# SPDX-License-Identifier: Apache-2.0
"""Spec 062 R-6: a bounded preview of a session file.

- CSV and Excel: the header and at most ``MAX_ROWS`` rows (Excel: the
  first sheet, with every sheet name), the total row count and whether
  the rows were cut;
- text, Markdown, JSON and SQL: at most ``MAX_TEXT_BYTES`` bytes;
- anything else: no content.

Every value is returned as a string (or null).  Formulas are not
evaluated: an Excel cell holding a formula is shown as its cached value
when there is one, else as the formula text.  Nothing here interprets
the content; the page shows it as text only.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_ROWS = 100
MAX_TEXT_BYTES = 64 * 1024
MAX_COLUMNS = 100
MAX_CELL_CHARS = 1000
_TEXT_TYPES = (".txt", ".md", ".json", ".sql", ".log")


def _cell(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= MAX_CELL_CHARS else \
        text[:MAX_CELL_CHARS] + "…"


def _table(columns: List[Any], rows: List[List[Any]], total: int,
           sheets: Optional[List[str]] = None) -> Dict[str, Any]:
    width = min(max([len(columns)] + [len(r) for r in rows] or [0]),
                MAX_COLUMNS)
    header = [_cell(c) or "" for c in list(columns)[:width]]
    header += [""] * (width - len(header))
    body = [[_cell(v) for v in (list(r)[:width] + [None] * (width - len(r)))]
            for r in rows]
    return {"kind": "table", "columns": header, "rows": body,
            "total_rows": total, "truncated": total > len(body),
            "sheets": sheets or [], "text": None}


def _csv(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8-sig", errors="replace",
                   newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None) or []
        rows: List[List[Any]] = []
        total = 0
        for row in reader:
            total += 1
            if len(rows) < MAX_ROWS:
                rows.append(row)
    return _table(header, rows, total)


def _xlsx(path: Path) -> Dict[str, Any]:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = [ws.title for ws in wb.worksheets]
        if not wb.worksheets:
            return _table([], [], 0, sheets)
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        header = list(next(it, None) or [])
        rows: List[List[Any]] = []
        for row in it:
            if len(rows) >= MAX_ROWS:
                break
            rows.append(list(row))
        total = max((ws.max_row or 0) - 1, len(rows))
        return _table(header, rows, total, sheets)
    finally:
        wb.close()


def _text(path: Path) -> Dict[str, Any]:
    with path.open("rb") as fh:
        data = fh.read(MAX_TEXT_BYTES + 1)
    cut = len(data) > MAX_TEXT_BYTES
    text = data[:MAX_TEXT_BYTES].decode("utf-8", errors="replace")
    return {"kind": "text", "columns": [], "rows": [], "total_rows": None,
            "truncated": cut, "sheets": [], "text": text}


def preview_file(path: Path, filename: str,
                 media_type: Optional[str] = None) -> Dict[str, Any]:
    ext = Path(filename or "").suffix.lower()
    try:
        if ext == ".csv":
            return _csv(path)
        if ext in (".xlsx", ".xlsm"):
            return _xlsx(path)
        if ext in _TEXT_TYPES or (media_type or "").startswith("text/"):
            return _text(path)
    except Exception:  # noqa: BLE001 - an unreadable file has no preview
        pass
    return {"kind": "none", "columns": [], "rows": [], "total_rows": None,
            "truncated": False, "sheets": [], "text": None}
