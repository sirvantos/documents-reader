"""Synthetic interrupted-clause pages (research R-4): reading order and clean text."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

from docreader.cleanup import DocumentText, PageLines, build_document_text, mark_page_furniture
from docreader.config import ReadingSettings
from docreader.pagetext import Line, layout_page, read_page_chars, read_page_rules
from tests.synthetic.make_pdfs import (
    INTERRUPTED_CLAUSE_RU_PAGES,
    INTERRUPTING_LINES_RU,
    make_contract_interrupted_ru,
)

SETTINGS = ReadingSettings()


@dataclass
class ReadPage:
    number: int
    width: float
    height: float
    lines: list[Line]


def _read_pages(path: Path) -> list[ReadPage]:
    """Every page read the way reading.py reads it (layout_page, no rules, no rotation)."""
    pdf = pdfium.PdfDocument(str(path))
    pages: list[ReadPage] = []
    try:
        for number in range(len(pdf)):
            page = pdf[number]
            try:
                left, bottom, right, top = page.get_cropbox()
                width, height = right - left, top - bottom
                layout = layout_page(
                    read_page_chars(page),
                    rotation=page.get_rotation() % 360,
                    width=width,
                    height=height,
                    rules=read_page_rules(page),
                    settings=SETTINGS,
                )
            finally:
                page.close()
            pages.append(ReadPage(number + 1, width, height, layout.lines))
    finally:
        pdf.close()
    return pages


def _clean_text(pages: list[ReadPage]) -> DocumentText:
    """Furniture marked, then the clean text built, as reading.clean_document_text does."""
    mark_page_furniture(
        [PageLines(p.number, p.height, p.lines, p.width) for p in pages], SETTINGS
    )
    return build_document_text([(p.number, p.lines) for p in pages])


def _index_of(lines: list[Line], text: str) -> int:
    found = [ln.index for ln in lines if ln.text == text]
    assert len(found) == 1, f"{text!r} found {len(found)} times"
    return found[0]


def test_interrupted_document_has_one_page_per_clause(tmp_path: Path) -> None:
    path = make_contract_interrupted_ru(tmp_path / "interrupted.pdf")
    assert len(_read_pages(path)) == len(INTERRUPTED_CLAUSE_RU_PAGES) == 3


def test_each_page_has_clause_lines_and_interrupting_line_between_first_two(
    tmp_path: Path,
) -> None:
    path = make_contract_interrupted_ru(tmp_path / "interrupted.pdf")
    pages = _read_pages(path)
    for page, clause, number in zip(
        pages, INTERRUPTED_CLAUSE_RU_PAGES, INTERRUPTING_LINES_RU, strict=True
    ):
        texts = [ln.text for ln in page.lines]
        clause_lines = [t for t in texts if t in clause]
        assert len(clause) == 3
        assert clause_lines == list(clause)
        first, second = clause[0], clause[1]
        assert texts.count(number) == 1
        assert texts.index(first) < texts.index(number) < texts.index(second)


def test_interrupting_numbers_are_page_numbers_and_leave_the_clean_text(
    tmp_path: Path,
) -> None:
    path = make_contract_interrupted_ru(tmp_path / "interrupted.pdf")
    pages = _read_pages(path)
    doc = _clean_text(pages)
    for page, number in zip(pages, INTERRUPTING_LINES_RU, strict=True):
        line = next(ln for ln in page.lines if ln.text == number)
        assert line.role == "page_number"
    assert "Стр." not in doc.text


def test_page_one_clause_is_consecutive_in_clean_text(tmp_path: Path) -> None:
    path = make_contract_interrupted_ru(tmp_path / "interrupted.pdf")
    doc = _clean_text(_read_pages(path))
    assert "\n".join(INTERRUPTED_CLAUSE_RU_PAGES[0]) in doc.text


def test_page_one_spans_point_to_clause_lines_only(tmp_path: Path) -> None:
    path = make_contract_interrupted_ru(tmp_path / "interrupted.pdf")
    pages = _read_pages(path)
    doc = _clean_text(pages)
    page_one = pages[0]
    clause_indexes = {_index_of(page_one.lines, t) for t in INTERRUPTED_CLAUSE_RU_PAGES[0]}
    interrupting_index = _index_of(page_one.lines, INTERRUPTING_LINES_RU[0])
    span_indexes = {s.line_index for s in doc.spans if s.page_number == 1}
    assert interrupting_index not in span_indexes
    assert span_indexes == clause_indexes
    for span in doc.spans:
        if span.page_number == 1:
            line = next(ln for ln in page_one.lines if ln.index == span.line_index)
            assert doc.text[span.start : span.end] == line.text
