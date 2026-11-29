"""The page view on read synthetic documents (feature 12b; T008 US1, T011 US2, T013 US3).

`open_view(conn, settings, PageRequest(...), image_dir=...)` reads what reading (03) and
recognition (13) stored and draws the shown page with `pageimage` (research R-1). The
geometry is checked through a spy on `pageimage.render_page`: the view must call the
module's functions (FR-010), so the spy sees the very boxes that were drawn.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

from docreader import pageimage
from docreader.config import Settings, load_settings
from docreader.pageimage import DPI
from docreader.pageview import PageRequest, PageView, QuoteInput, open_view
from tests.integration.test_recognize import add
from tests.integration.test_recognize_reading import read
from tests.integration.test_recognize_recorded import recognised
from tests.synthetic.make_pdfs import make_contract_interrupted_ru, make_contract_ru

SCALE = DPI / 72
Span = tuple[int, int, int, int]


# --- helpers ---------------------------------------------------------------------------


@pytest.fixture
def settings(cli) -> Settings:
    """Settings of the test data folder (the `cli` fixture points the env at it)."""
    return load_settings()


@pytest.fixture
def image_dir(tmp_path: Path) -> Path:
    return tmp_path / "screen-pages"


class RenderSpy:
    """Wraps `pageimage.render_page` and `line_boxes`; records calls and drawn boxes."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.renders: list[dict[str, Any]] = []
        self.line_box_calls = 0
        real_render, real_boxes = pageimage.render_page, pageimage.line_boxes

        def render(*args: Any, **kwargs: Any) -> dict[str, Any]:
            info = real_render(*args, **kwargs)
            self.renders.append({"page": args[1], "turn": kwargs.get("turn", 0), **info})
            return info

        def boxes(*args: Any, **kwargs: Any) -> Any:
            self.line_box_calls += 1
            return real_boxes(*args, **kwargs)

        monkeypatch.setattr(pageimage, "render_page", render)
        monkeypatch.setattr(pageimage, "line_boxes", boxes)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> RenderSpy:
    return RenderSpy(monkeypatch)


def spans_of(db: psycopg.Connection, doc: str) -> list[Span]:
    return db.execute(
        "SELECT start, end_, page_number, line_index FROM text_span"
        " WHERE document_id = %s ORDER BY start",
        (doc,),
    ).fetchall()


def text_of(db: psycopg.Connection, doc: str) -> str:
    row = db.execute("SELECT text FROM document_text WHERE document_id = %s", (doc,)).fetchone()
    assert row is not None
    return str(row[0])


def range_of(spans: list[Span], first: int, last: int) -> tuple[int, int]:
    """`[start, end)` from the start of span `first` to the end of span `last` (indexes)."""
    return spans[first][0], spans[last][1]


def overlapping_lines(
    db: psycopg.Connection, doc: str, start: int, end: int, page: int
) -> set[int]:
    """The lines `pageimage.quote_lines` gives for the range on `page` (FR-010)."""
    return set(pageimage.quote_lines(db, doc, start, end).get(page, []))


def table_counts(db: psycopg.Connection) -> dict[str, int]:
    names = [
        r[0] for r in db.execute(
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1"
        )
    ]
    counts = {}
    for name in names:
        row = db.execute(f'SELECT count(*) FROM "{name}"').fetchone()
        assert row is not None
        counts[name] = int(row[0])
    return counts


def original(db: psycopg.Connection, settings: Settings, doc: str) -> Path:
    row = db.execute("SELECT sha256 FROM document WHERE id = %s", (doc,)).fetchone()
    assert row is not None
    return settings.originals_dir / f"{row[0]}.pdf"


def fingerprint(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


def iou(a: list[float], b: list[float]) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    inter = max(width, 0.0) * max(height, 0.0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


@pytest.fixture
def contract(cli, db, tmp_path: Path) -> str:
    (doc,), _ = add(cli, tmp_path / "contract", lambda p: make_contract_ru(p, pages=3))
    read(cli, doc)
    return doc


@pytest.fixture
def interrupted(cli, db, tmp_path: Path) -> str:
    (doc,), _ = add(cli, tmp_path / "interrupted", make_contract_interrupted_ru)
    read(cli, doc)
    return doc


ViewFn = Callable[..., PageView]


@pytest.fixture
def view(db: psycopg.Connection, settings: Settings, image_dir: Path) -> ViewFn:
    def run(doc: str, **kwargs: Any) -> PageView:
        request = PageRequest(document_id=doc, **kwargs)
        return open_view(db, settings, request, image_dir=image_dir)

    return run


@pytest.fixture
def unchanged(db: psycopg.Connection) -> Iterator[None]:
    """No row of any table changes while the test runs (12a FR-015)."""
    before = table_counts(db)
    yield
    assert table_counts(db) == before


# --- US1: the page with the quote highlighted (T008) -------------------------------------


def test_range_opens_its_start_page_with_its_lines(
    db, settings, contract, view, spy, image_dir, unchanged
) -> None:
    spans = spans_of(db, contract)
    start, end = range_of(spans, 3, 4)
    page = spans[3][2]
    before = fingerprint(original(db, settings, contract))
    result = view(contract, quote=QuoteInput(start=start, end=end))
    assert result.page == page
    assert set(result.highlighted) == overlapping_lines(db, contract, start, end, page)
    assert result.highlighted == tuple(sorted(result.highlighted))
    assert result.notes == ()
    assert (result.places, result.parts, result.part) == (1, 1, 1)
    assert result.page_count == 3
    assert result.image is not None and result.image.suffix == ".png"
    assert result.image.parent == image_dir and result.image.is_file()
    assert len(spy.renders) == 1 and spy.line_box_calls >= 1
    assert len(spy.renders[0]["boxes"]) == len(result.highlighted)
    assert fingerprint(original(db, settings, contract)) == before  # FR-009


def test_phrase_gives_the_same_page_and_lines(db, contract, view, spy) -> None:
    spans = spans_of(db, contract)
    start, end = range_of(spans, 3, 4)
    by_range = view(contract, quote=QuoteInput(start=start, end=end))
    by_phrase = view(contract, quote=QuoteInput(phrase=text_of(db, contract)[start:end]))
    assert (by_phrase.page, by_phrase.highlighted, by_phrase.places) == (
        by_range.page, by_range.highlighted, 1
    )


def test_quote_across_two_pages(db, contract, view, spy) -> None:
    spans = spans_of(db, contract)
    last_of_one = max(i for i, s in enumerate(spans) if s[2] == 1)
    assert spans[last_of_one + 1][2] == 2
    start, end = range_of(spans, last_of_one, last_of_one + 1)
    first = view(contract, quote=QuoteInput(start=start, end=end))
    assert (first.page, first.part, first.parts) == (1, 1, 2)
    assert set(first.highlighted) == overlapping_lines(db, contract, start, end, 1)
    second = view(contract, quote=QuoteInput(start=start, end=end), part=2)
    assert (second.page, second.part, second.parts) == (2, 2, 2)
    assert second.highlighted
    assert set(second.highlighted) == overlapping_lines(db, contract, start, end, 2)


def test_interrupted_lines_leave_the_page_number_out(db, interrupted, view, spy) -> None:
    page_one = [s for s in spans_of(db, interrupted) if s[2] == 1]
    assert {s[3] for s in page_one} == {0, 2, 3}  # line 1 is the page number (furniture)
    start, end = page_one[0][0], page_one[-1][1]
    result = view(interrupted, quote=QuoteInput(start=start, end=end))
    assert result.highlighted == (0, 2, 3)
    assert len(spy.renders[0]["boxes"]) == 3


def test_repeated_request_reuses_the_image(db, contract, view, spy) -> None:
    spans = spans_of(db, contract)
    quote = QuoteInput(start=spans[0][0], end=spans[0][1])
    first = view(contract, quote=quote)
    again = view(contract, quote=quote)
    assert first.image == again.image
    assert len(spy.renders) == 1


@pytest.mark.parametrize("variant", [
    "rotated_90",
    "rotated_180",
    pytest.param("page_rotate_90", marks=pytest.mark.xfail(
        strict=True,
        reason="known defect, deferred by the analyst 2026-11-29: the recording of a scan"
        " page with /Rotate 90 gives no recognised lines (feature 13), so there is nothing"
        " to highlight",
    )),
])
def test_scan_lines_are_highlighted_upright(
    cli, db, tmp_path: Path, use_engine, view, spy, variant: str
) -> None:
    doc, pdf = recognised(cli, db, tmp_path, use_engine, variant)
    truth = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    spans = [s for s in spans_of(db, doc) if s[2] == 1]
    assert len(spans) >= 3, "the recording gives too few lines to test"
    start, end = spans[1][0], spans[2][1]
    result = view(doc, quote=QuoteInput(start=start, end=end))
    assert result.page == 1
    assert set(result.highlighted) == overlapping_lines(db, doc, start, end, 1)
    drawn = spy.renders[-1]
    assert drawn["height"] > drawn["width"], "the page is not shown upright"
    height_pt = drawn["height"] / SCALE
    truth_pixels = [
        [b[0] * SCALE, (height_pt - b[3]) * SCALE, b[2] * SCALE, (height_pt - b[1]) * SCALE]
        for b in (line["bbox"] for line in truth["pages"][0]["lines"])
    ]
    assert len(drawn["boxes"]) == len(result.highlighted)
    for box in drawn["boxes"]:
        assert max(iou(box, t) for t in truth_pixels) >= 0.5, (variant, box)


# --- US2: honest messages when the place is unknown (T011) -------------------------------

NOT_READ = (
    "Документ ещё не прочитан: страницы показаны без выделения."
    " Прочитать: `docreader read {doc}`."
)
STALE = (
    "Текст документа изменился после того, как цитата была взята; выделение может не совпадать."
)
EMPTY_PAGE = (
    "На странице нет строк текста (на странице нет распознанного текста); ничего не выделено."
)


def codes(result: PageView) -> tuple[str, ...]:
    return tuple(n.code for n in result.notes)


def test_absent_phrase_keeps_the_open_page(contract, view, spy, unchanged) -> None:
    result = view(contract, quote=QuoteInput(phrase="Такой фразы в договоре нет"), open_page=2)
    assert (result.page, result.highlighted, result.places) == (2, (), 0)
    assert codes(result) == ("not_found",)
    assert result.image is not None
    assert view(contract, quote=QuoteInput(phrase="Такой фразы в договоре нет")).page == 1


def test_phrase_in_several_places(db, contract, view, spy) -> None:
    from docreader.textnorm import locate

    text = text_of(db, contract)
    word = next(w for w in dict.fromkeys(text.split()) if len(w) > 5 and len(locate(text, w)) >= 2)
    found = locate(text, word)
    result = view(contract, quote=QuoteInput(phrase=word), place=2)
    assert result.places == len(found) and result.place == 2
    assert codes(result) == ("several_places",)
    start, end = found[1]
    expected_page = min(pageimage.quote_lines(db, contract, start, end))
    assert result.page == expected_page
    assert set(result.highlighted) == overlapping_lines(db, contract, start, end, expected_page)


def test_a_missing_span_marks_only_the_rest(db, contract, view, spy) -> None:
    spans = spans_of(db, contract)
    start, end = range_of(spans, 3, 5)
    db.execute(
        "DELETE FROM text_span WHERE document_id = %s AND start = %s", (contract, spans[4][0])
    )
    result = view(contract, quote=QuoteInput(start=start, end=end))
    assert codes(result) == ("partly_unmarked",)
    assert spans[4][3] not in result.highlighted
    assert {spans[3][3], spans[5][3]} <= set(result.highlighted)


@pytest.fixture
def mixed(cli, db, tmp_path: Path) -> str:
    from tests.synthetic.make_pdfs import make_mixed

    (doc,), _ = add(cli, tmp_path / "mixed", make_mixed)
    read(cli, doc)  # no recognition: the image pages have no recognised text
    return doc


def _image_page(db, doc: str) -> int:
    row = db.execute(
        "SELECT page_number FROM page WHERE document_id = %s AND kind <> 'text'"
        " ORDER BY page_number LIMIT 1",
        (doc,),
    ).fetchone()
    assert row is not None, "make_mixed has no image page"
    return int(row[0])


def test_quote_open_on_a_page_without_lines(db, mixed, view, spy) -> None:
    spans = spans_of(db, mixed)
    text = text_of(db, mixed)
    phrase = text[spans[0][0]:spans[0][1]]
    image_page = _image_page(db, mixed)
    result = view(mixed, quote=QuoteInput(phrase=phrase), page=image_page)
    assert (result.page, result.highlighted) == (image_page, ())
    assert codes(result) == ("no_lines",)
    assert result.notes[0].text == EMPTY_PAGE


def test_unread_document_says_only_not_read(cli, db, tmp_path, view, spy) -> None:
    (doc,), _ = add(cli, tmp_path / "unread", lambda p: make_contract_ru(p, pages=2))
    before = table_counts(db)
    for quote in (None, QuoteInput(phrase="Подрядчик"), QuoteInput(start=0, end=10)):
        result = view(doc, quote=quote)
        assert (result.page, result.highlighted, result.page_count) == (1, (), 2)
        assert codes(result) == ("not_read",)
        assert result.notes[0].text == NOT_READ.format(doc=doc)
        assert result.image is not None
    assert table_counts(db) == before


def test_stale_range_is_shown_with_a_note(db, contract, view, spy, unchanged) -> None:
    spans = spans_of(db, contract)
    start, end = range_of(spans, 3, 4)
    result = view(contract, quote=QuoteInput(start=start, end=end, text_sha256="0" * 64))
    assert codes(result) == ("stale",)
    assert result.notes[0].text == STALE
    assert set(result.highlighted) == overlapping_lines(db, contract, start, end, result.page)
    length = len(text_of(db, contract))
    beyond = view(
        contract, quote=QuoteInput(start=length - 5, end=length + 50, text_sha256="0" * 64),
        open_page=2,
    )
    assert codes(beyond) == ("stale",)
    assert (beyond.page, beyond.highlighted) == (2, ())


def test_unknown_document(view, spy, unchanged) -> None:
    result = view("D-9999")
    assert (result.page, result.page_count, result.image, result.highlighted) == (
        None, None, None, ()
    )
    assert codes(result) == ("document_missing",)
    assert result.notes[0].text == "Документа D-9999 нет в реестре."
    assert spy.renders == []


def test_missing_and_changed_original(db, settings, contract, view, spy) -> None:
    path = original(db, settings, contract)
    saved = path.read_bytes()
    path.unlink()
    missing = view(contract)
    assert codes(missing) == ("file_missing",) and missing.image is None
    assert missing.notes[0].text == (
        f"Исходный файл документа {contract} не найден в папке данных."
    )
    path.write_bytes(saved + b"\n")
    changed = view(contract)
    assert codes(changed) == ("file_changed",) and changed.image is None
    assert changed.notes[0].text == (
        f"Исходный файл документа {contract} изменён (SHA-256 не совпадает);"
        " проверить: `docreader verify`."
    )
    assert spy.renders == []


def test_original_is_hashed_once_while_unchanged(
    db, settings, contract, view, spy, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from docreader import pageview

    calls: list[Path] = []
    real = pageview._file_sha256

    def counting(path: Path) -> str:
        calls.append(path)
        return real(path)

    monkeypatch.setattr(pageview, "_file_sha256", counting)
    pageview._HASHES.clear()
    view(contract)
    view(contract, page=2)
    assert len(calls) == 1
    path = original(db, settings, contract)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    view(contract, page=3)
    assert len(calls) == 2


def test_page_out_of_range_keeps_the_open_page(contract, view, spy) -> None:
    result = view(contract, page=4, open_page=2)
    assert result.page == 2
    assert codes(result) == ("page_out_of_range",)
    assert result.notes[0].text == "Страниц в документе: 3; страницы 4 нет."
    assert result.image is not None
    assert view(contract, page=9).page == 1


# --- US3: paging (T013) ----------------------------------------------------------------


def test_no_quote_opens_the_first_page(contract, view, spy, unchanged) -> None:
    result = view(contract)
    assert (result.page, result.page_count, result.highlighted, result.notes) == (1, 3, (), ())
    assert view(contract, page=3).page == 3


def test_no_quote_on_a_page_without_lines_says_so(db, mixed, view, spy) -> None:  # U1
    result = view(mixed, page=_image_page(db, mixed))
    assert result.highlighted == ()
    assert codes(result) == ("no_lines",)
    assert result.notes[0].text == EMPTY_PAGE


def test_paging_with_a_quote_keeps_its_lines(db, contract, view, spy) -> None:
    spans = spans_of(db, contract)
    last_of_one = max(i for i, s in enumerate(spans) if s[2] == 1)
    start, end = range_of(spans, last_of_one, last_of_one + 1)
    quote = QuoteInput(start=start, end=end)
    on_two = view(contract, quote=quote, page=2)
    assert on_two.page == 2
    assert set(on_two.highlighted) == overlapping_lines(db, contract, start, end, 2)
    assert on_two.highlighted
    on_three = view(contract, quote=quote, page=3)
    assert (on_three.page, on_three.highlighted, on_three.notes) == (3, (), ())


def test_only_the_asked_pages_are_drawn(cli, db, tmp_path, view, spy) -> None:
    import time

    from tests.synthetic.make_pdfs import make_digital

    (doc,), _ = add(cli, tmp_path / "long", lambda p: make_digital(p, pages=12))
    read(cli, doc)
    began = time.perf_counter()
    for page in range(1, 13):
        assert view(doc, page=page).page == page
    elapsed = time.perf_counter() - began
    assert [r["page"] for r in spy.renders] == list(range(1, 13))
    print(f"\n12 pages opened in {elapsed:.2f} s ({elapsed / 12:.3f} s per page)")  # R-11


# --- a typed phrase in another case (analyst's decision 2026-11-30, quickstart Б1) -------

CASE_IGNORED = "Цитата найдена без учёта регистра."


def test_phrase_in_another_case_is_found_with_a_note(db, contract, view, spy) -> None:
    spans = spans_of(db, contract)
    start, end = range_of(spans, 3, 4)
    exact = text_of(db, contract)[start:end]
    by_exact = view(contract, quote=QuoteInput(phrase=exact))
    assert "case_ignored" not in codes(by_exact)
    for typed in (exact.upper(), exact.lower()):
        if typed == exact:
            continue
        result = view(contract, quote=QuoteInput(phrase=typed))
        assert (result.page, result.highlighted) == (by_exact.page, by_exact.highlighted)
        assert codes(result)[0] == "case_ignored"
        assert result.notes[0].text == CASE_IGNORED


def test_exact_case_wins_over_the_fallback(db, contract, view, spy) -> None:
    from docreader.textnorm import locate

    text = text_of(db, contract)
    # a word whose exact form occurs fewer times than its case-insensitive form
    word = next(
        w for w in dict.fromkeys(text.split())
        if len(w) > 5 and w[0].isupper()
        and 0 < len(locate(text, w)) < len(locate(text.lower(), w.lower()))
    )
    result = view(contract, quote=QuoteInput(phrase=word))
    assert result.places == len(locate(text, word))
    assert "case_ignored" not in codes(result)
