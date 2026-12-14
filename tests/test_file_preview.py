# SPDX-License-Identifier: Apache-2.0
"""Spec 062 R-6: the bounded file preview (acceptance item 7)."""
from __future__ import annotations

import io

from retriva.ingestion_api import file_preview as fp


def _write(tmp_path, name, data: bytes):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_csv_is_cut_at_the_row_limit(tmp_path):
    rows = "\n".join(f"{i},x{i}" for i in range(250))
    path = _write(tmp_path, "a.csv", ("id,name\n" + rows + "\n").encode())
    out = fp.preview_file(path, "a.csv")
    assert out["kind"] == "table" and out["columns"] == ["id", "name"]
    assert len(out["rows"]) == fp.MAX_ROWS
    assert out["total_rows"] == 250 and out["truncated"] is True


def test_values_stay_plain_text(tmp_path):
    path = _write(tmp_path, "a.csv",
                  b'name,link\n<script>alert(1)</script>,'
                  b'"=HYPERLINK(""http://x.example"")"\n')
    out = fp.preview_file(path, "a.csv")
    assert out["rows"] == [["<script>alert(1)</script>",
                            '=HYPERLINK("http://x.example")']]


def test_xlsx_first_sheet_with_sheet_names(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Clienti"
    ws.append(["vat", "city"])
    for i in range(120):
        ws.append([f"IT{i:011d}", "Pisa"])
    ws2 = wb.create_sheet("Note")
    ws2.append(["x"])
    ws["C2"] = "=1+1"
    buf = io.BytesIO()
    wb.save(buf)
    path = _write(tmp_path, "a.xlsx", buf.getvalue())
    out = fp.preview_file(path, "a.xlsx")
    assert out["kind"] == "table" and out["sheets"] == ["Clienti", "Note"]
    assert out["columns"][:2] == ["vat", "city"]
    assert len(out["rows"]) == fp.MAX_ROWS and out["truncated"] is True
    assert out["total_rows"] == 120
    # No formula is evaluated: no cached value, so nothing is computed.
    assert out["rows"][0][2] in (None, "=1+1")


def test_text_is_cut_at_64_kib(tmp_path):
    path = _write(tmp_path, "b0.txt", b"UPDATE x SET y = 1;\n" * 5000)
    out = fp.preview_file(path, "b0.txt")
    assert out["kind"] == "text" and out["truncated"] is True
    assert len(out["text"].encode()) <= fp.MAX_TEXT_BYTES


def test_other_types_have_no_content(tmp_path):
    path = _write(tmp_path, "a.pdf", b"%PDF-1.4")
    assert fp.preview_file(path, "a.pdf", "application/pdf")["kind"] == "none"


def test_an_unreadable_workbook_has_no_preview(tmp_path):
    path = _write(tmp_path, "bad.xlsx", b"not a zip")
    assert fp.preview_file(path, "bad.xlsx")["kind"] == "none"
