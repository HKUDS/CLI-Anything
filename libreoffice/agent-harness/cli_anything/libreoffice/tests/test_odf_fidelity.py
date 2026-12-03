"""ODF fidelity tests for the LibreOffice harness.

These tests never touch a LibreOffice installation: they build project dicts,
serialise them with the ODF writers and inspect the resulting package.  They
cover the defects fixed in this PR:

* ``table:formula`` used an ``of:`` prefix whose namespace was never declared,
  so LibreOffice rendered every formula cell as ``#VALUE! 510``.
* writer tables had no style at all: empty ``table:table-cell`` elements with
  no borders and no header row, which rendered as an invisible table.
* impress slides used plain text boxes that LO filled with a solid colour and
  gave both title and body the same size.
"""

import os
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from cli_anything.libreoffice.core import document as doc_mod
from cli_anything.libreoffice.core import writer as writer_mod
from cli_anything.libreoffice.core import calc as calc_mod
from cli_anything.libreoffice.core import impress as impress_mod
from cli_anything.libreoffice.core.export import to_odt, to_ods, to_odp


# ── Helpers ──────────────────────────────────────────────────────

def _png_bytes(width: int = 4, height: int = 4) -> bytes:
    """Build a minimal, valid PNG without depending on Pillow."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x1f\x38\x64" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _content_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        return zf.read("content.xml").decode("utf-8")


@pytest.fixture()
def tmp(tmp_path):
    return tmp_path


# ── Calc: formulas ───────────────────────────────────────────────

def test_formula_declares_of_namespace(tmp):
    project = doc_mod.create_document("calc", "formula")
    calc_mod.set_cell(project, "B2", 128, cell_type="float")
    calc_mod.set_cell(project, "C2", 9800, cell_type="float")
    calc_mod.set_cell(project, "D2", "", formula="=B2*C2")

    out = tmp / "formula.ods"
    to_ods(project, str(out))
    xml = _content_xml(out)

    assert 'xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2"' in xml
    assert 'table:formula="of:=B2*C2"' in xml
    # The namespace must be declared before first use, on the root element.
    assert xml.index("xmlns:of=") < xml.index('table:formula="of:')


def test_formula_without_prefix_is_untouched(tmp):
    project = doc_mod.create_document("calc", "noformula")
    calc_mod.set_cell(project, "A1", "hello")

    out = tmp / "plain.ods"
    to_ods(project, str(out))
    xml = _content_xml(out)

    assert "xmlns:of=" not in xml  # no formula -> no extra namespace
    assert "hello" in xml


# ── Writer: tables ───────────────────────────────────────────────

def test_table_gets_styles_and_header(tmp):
    project = doc_mod.create_document("writer", "table")
    writer_mod.add_table(project, 2, 3, data=[["品类", "销量", "单价"], ["手镯", "128", "9800"]])

    out = tmp / "table.odt"
    to_odt(project, str(out))
    xml = _content_xml(out)

    assert 'table:style-name="Table0_tbl"' in xml
    assert 'table:style-name="Table0_col"' in xml
    assert 'table:style-name="Table0_cell"' in xml
    assert 'table:style-name="Table0_hdr"' in xml
    assert 'fo:border="0.5pt solid #808080"' in xml
    assert 'fo:background-color="#EEF2F7"' in xml
    assert ">品类<" in xml and ">128<" in xml


def test_table_without_data_still_renders_cells(tmp):
    project = doc_mod.create_document("writer", "emptytable")
    writer_mod.add_table(project, 2, 2)

    out = tmp / "empty.odt"
    to_odt(project, str(out))
    xml = _content_xml(out)

    assert xml.count("<table:table-cell") >= 4
    assert 'fo:border="0.5pt solid #808080"' in xml


# ── Writer: images ───────────────────────────────────────────────

def test_image_is_packaged_and_manifested(tmp):
    image = tmp / "logo.png"
    image.write_bytes(_png_bytes())

    project = doc_mod.create_document("writer", "image")
    writer_mod.add_image(project, str(image), width="6cm", height="3cm")

    out = tmp / "image.odt"
    to_odt(project, str(out))

    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert "Pictures/image1.png" in names
        manifest = zf.read("META-INF/manifest.xml").decode("utf-8")
    assert 'manifest:full-path="Pictures/image1.png"' in manifest
    assert 'manifest:media-type="image/png"' in manifest

    xml = _content_xml(out)
    assert 'draw:image' in xml.split("<office:document-content")[1]
    assert "svg:width=\"6cm\"" in xml and "svg:height=\"3cm\"" in xml


def test_missing_image_fails_loudly(tmp):
    project = doc_mod.create_document("writer", "missing")

    with pytest.raises(FileNotFoundError):
        writer_mod.add_image(project, str(tmp / "nope.png"))


# ── Calc: cell formatting and column widths ──────────────────────

def test_cell_format_and_column_width(tmp):
    project = doc_mod.create_document("calc", "formatted")
    calc_mod.set_cell(project, "A1", "品类")
    calc_mod.set_cell(project, "C2", 9800, cell_type="float")
    calc_mod.format_cell(
        project, "A1", bold=True, bg="#1F3864", color="#FFFFFF", align="center"
    )
    calc_mod.format_cell(project, "C2", num_format="\u00a5#,##0.00")
    calc_mod.set_col_width(project, "A", "3.6cm")

    out = tmp / "formatted.ods"
    to_ods(project, str(out))
    xml = _content_xml(out)

    assert 'fo:background-color="#1F3864"' in xml
    assert 'fo:color="#FFFFFF"' in xml
    assert 'fo:font-weight="bold"' in xml
    assert 'fo:text-align="center"' in xml
    assert 'style:column-width="3.6cm"' in xml
    assert "<number:currency-symbol>\u00a5</number:currency-symbol>" in xml
    assert 'number:decimal-places="2"' in xml
    assert 'number:min-decimal-places="2"' in xml


# ── Impress: text styling ────────────────────────────────────────

def test_slide_text_has_no_default_fill_and_sized_text(tmp):
    project = doc_mod.create_document("impress", "deck")
    impress_mod.add_slide(project, title="Q4", content="目标")

    out = tmp / "deck.odp"
    to_odp(project, str(out))
    xml = _content_xml(out)

    assert 'draw:fill="none"' in xml
    assert 'draw:stroke="none"' in xml
    assert 'fo:font-size="30pt"' in xml
    assert 'fo:font-size="18pt"' in xml


def test_slide_image_becomes_draw_frame(tmp):
    image = tmp / "chart.png"
    image.write_bytes(_png_bytes(8, 8))

    project = doc_mod.create_document("impress", "chart")
    impress_mod.add_slide(project, title="图表")
    impress_mod.add_image(project, 0, str(image), x="12cm", y="5cm", width="10cm", height="6cm")

    out = tmp / "chart.odp"
    to_odp(project, str(out))
    xml = _content_xml(out)

    assert "Pictures/image1.png" in zipfile.ZipFile(out).namelist()
    assert 'svg:x="12cm"' in xml and 'svg:y="5cm"' in xml
    assert 'svg:width="10cm"' in xml and 'svg:height="6cm"' in xml
