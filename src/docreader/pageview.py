"""Page view area: the quote field, the page request and the result types (feature 12b).

Data model: specs/014-page-view-and-highlight/data-model.md («Типы `pageview`»);
research R-2, R-3. No Gradio and no database here: the module is a pure layer under
the screen.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from docreader import pageimage, pdfpages, textnorm
from docreader.config import Settings, copy_file
from docreader.errors import UserError

_RANGE = re.compile(r"^#\s*(\d+)\s*[-–—]\s*(\d+)\s*$")


@dataclass(frozen=True)
class QuoteInput:
    """A quote: a range `[start, end)` of the cleaned text, or a phrase (exactly one)."""

    start: int | None = None
    end: int | None = None
    text_sha256: str | None = None
    phrase: str | None = None

    def __post_init__(self) -> None:
        has_range = self.start is not None or self.end is not None
        if has_range:
            if self.start is None or self.end is None or self.phrase is not None:
                raise ValueError("a quote is a range (start and end) or a phrase, not both")
            if self.start < 0 or self.start >= self.end:
                raise ValueError("range: 0 <= start < end is required")
        else:
            if self.phrase is None:
                raise ValueError("a quote needs a range or a phrase")
            if self.text_sha256 is not None:
                raise ValueError("text_sha256 goes only with a range")


@dataclass(frozen=True)
class PageRequest:
    """What the screen asks for: a document, maybe a page, maybe a quote."""

    document_id: str
    page: int | None = None
    open_page: int | None = None
    quote: QuoteInput | None = None
    place: int = 1
    part: int = 1

    def __post_init__(self) -> None:
        document_id = self.document_id.strip()
        if not document_id:
            raise UserError("Укажите номер документа, например D-0001")
        object.__setattr__(self, "document_id", document_id)
        for name in ("page", "open_page"):
            value = getattr(self, name)
            if value is not None and value < 1:
                raise ValueError(f"{name} starts at 1")
        for name in ("place", "part"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} starts at 1")


@dataclass(frozen=True)
class Note:
    """A message beside the image: a code and a Russian text with the reason."""

    code: str
    text: str


@dataclass(frozen=True)
class Placement:
    """Where a quote lies: the page to show, its parts, the lines per page."""

    page: int
    parts: tuple[int, ...]
    lines: Mapping[int, tuple[int, ...]]
    places: int
    notes: tuple[Note, ...]


@dataclass(frozen=True)
class PageView:
    """The result of `open_view`: the shown page, its image and highlighted lines."""

    document_id: str
    page: int | None
    page_count: int | None
    image: Path | None
    highlighted: tuple[int, ...]
    part: int
    parts: int
    place: int
    places: int
    notes: tuple[Note, ...]


def parse_quote_input(raw: str) -> QuoteInput | None:
    """Read the quote field: empty -> None, `#start-end` -> range, else a phrase."""
    text = raw.strip()
    if not text:
        return None
    match = _RANGE.match(text)
    if match:
        start, end = int(match.group(1)), int(match.group(2))
        if start >= end:
            raise UserError("диапазон: начало должно быть меньше конца")
        return QuoteInput(start=start, end=end)
    if textnorm.is_empty_phrase(text):
        return None
    return QuoteInput(phrase=text)


# --- the rule: what to highlight and what to say (research R-3, R-4; FR-004) ---

NOT_FOUND = "Цитата не найдена в тексте документа; ничего не выделено."
PARTLY_UNMARKED = (
    "Часть цитаты не отмечена на странице: для неё не сохранено положение строк."
)
_NO_LINES = "На странице нет строк текста ({reason}); ничего не выделено."
_PAGE_UNREAD = "страница не прочитана"
_PAGE_EMPTY = "на странице нет распознанного текста"


def _no_lines(page: int, page_lines: Mapping[int, Collection[int]]) -> list[Note]:
    """Rule (г): the shown page has no `page_text`, or it has no lines."""
    if page not in page_lines:
        return [Note("no_lines", _NO_LINES.format(reason=_PAGE_UNREAD))]
    if not page_lines[page]:
        return [Note("no_lines", _NO_LINES.format(reason=_PAGE_EMPTY))]
    return []


def _places(count: int) -> str:
    """«в N местах» for N ≥ 2 (the locative plural does not change with N)."""
    return f"{count} местах"


CASE_IGNORED = "Цитата найдена без учёта регистра."


def _locate_ignoring_case(text: str, phrase: str) -> list[tuple[int, int]]:
    """`textnorm.locate` without case, for a phrase typed on the screen (not for the quote
    check of features 05 and 09, which stays exact). Offsets stay valid only when lower
    case keeps the length of the text; otherwise nothing is found rather than guessed."""
    lowered = text.lower()
    if len(lowered) != len(text):
        return []
    return list(textnorm.locate(lowered, phrase.lower()))


def place_quote(
    places: Sequence[tuple[int, int]] | None,
    spans: Sequence[tuple[int, int, int, int]],
    page_lines: Mapping[int, Collection[int]],
    text: str,
    *,
    place: int = 1,
    part: int = 1,
    page: int | None = None,
    open_page: int | None = None,
) -> Placement:
    """Decide the page to show, the lines to highlight and the notes (research R-3).

    `places` — `[start, end)` of every place of the quote in `text` (one for a range,
    what `textnorm.locate` found for a phrase), `None` when no quote is open. `spans` —
    `text_span` rows `(start, end_, page, line_index)`; `page_lines` — the line numbers
    of `page_text.lines` per page (a page without `page_text` is absent). `page` is the
    page asked for explicitly, `open_page` the page shown now. Nothing is guessed: a line
    is highlighted only when a span of the chosen place points to it and the page has it.
    """
    if places is None:
        shown = page or 1
        return Placement(shown, (), {}, 0, tuple(_no_lines(shown, page_lines)))
    for start, end in places:
        if not 0 <= start < end <= len(text):
            raise UserError(
                f"Диапазон цитаты {start}–{end} вне текста документа "
                f"(в тексте {len(text)} знаков)"
            )
    if not places:  # rule (а)
        shown = page or open_page or 1
        found_none = [Note("not_found", NOT_FOUND), *_no_lines(shown, page_lines)]
        return Placement(shown, (), {}, 0, tuple(found_none))
    if place > len(places):
        raise UserError(f"Места {place} нет: цитата найдена в {_places(len(places))}")
    notes: list[Note] = []
    if len(places) > 1:  # rule (б)
        notes.append(Note(
            "several_places",
            f"Цитата найдена в {_places(len(places))}; показано место {place}.",
        ))
    start, end = places[place - 1]
    # the overlap rule of pageimage.quote_lines (FR-010)
    overlapping = sorted((s for s in spans if s[0] < end and s[1] > start), key=lambda s: s[0])
    by_page: dict[int, set[int]] = {}
    partly = False
    covered = [False] * (end - start)
    for s_start, s_end, s_page, index in overlapping:
        for k in range(max(s_start, start), min(s_end, end)):
            covered[k - start] = True
        if index in page_lines.get(s_page, ()):
            by_page.setdefault(s_page, set()).add(index)
        else:  # rule (в): the span points to a line the page does not have
            partly = True
    if any(not c and not text[start + k].isspace() for k, c in enumerate(covered)):
        partly = True  # rule (в): a character of the quote belongs to no line
    parts = tuple(sorted(by_page))
    if parts and part > len(parts):
        raise UserError(f"Части {part} нет: цитата лежит на страницах: {len(parts)}")
    shown = page or (parts[part - 1] if parts else open_page or 1)
    if partly:
        notes.append(Note("partly_unmarked", PARTLY_UNMARKED))
    notes.extend(_no_lines(shown, page_lines))  # rule (г)
    lines = {p: tuple(sorted(by_page[p])) for p in parts}
    return Placement(shown, parts, lines, len(places), tuple(notes))


# --- the view: read what is stored and draw the page (research R-1, R-4..R-6) ---

_PDFIUM_LOCK = threading.Lock()  # pdfium is not thread-safe: open + render + close in one go


def _image_key(text_sha256: str, highlighted: Sequence[int], turn: int, rotation: int) -> str:
    raw = f"{text_sha256}|{list(highlighted)}|{turn}|{rotation}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


_HASHES: dict[tuple[str, int, int], str] = {}
# Unlocked on purpose: a race at worst hashes a file twice and stores the same value.

_STALE = (
    "Текст документа изменился после того, как цитата была взята; "
    "выделение может не совпадать."
)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _original_sha256(path: Path) -> str:
    """SHA-256 of the original, cached by path, size and mtime (research R-7)."""
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    cached = _HASHES.get(key)
    if cached is None:
        cached = _file_sha256(path)
        _HASHES[key] = cached
    return cached


def copy_state(settings: Settings, document: Mapping[str, Any]) -> str:
    """State of the document's copy in the data folder: "ok", "missing" or "changed".

    ``document`` is a registry row (``sha256``, ``copy_path``); the hash is cached (R-8).
    """
    copy = copy_file(settings, document["copy_path"])
    if not copy.is_file():
        return "missing"
    if _original_sha256(copy) != document["sha256"]:
        return "changed"
    return "ok"


def _bare(doc: str, page_count: int | None, note: Note) -> PageView:
    return PageView(doc, None, page_count, None, (), 1, 0, 1, 0, (note,))


def out_of_range_text(page_count: int, asked: int) -> str:
    """The note for a page number the document does not have (shared with the screen)."""
    return f"Страниц в документе: {page_count}; страницы {asked} нет."


@dataclass(frozen=True)
class _Placed:
    """Where the quote landed: the shown page, its marked lines, and the part and place counters."""

    shown: int
    highlighted: Sequence[int]
    text_sha256: str
    part: int
    parts: int
    place: int
    places: int


def _place_in_text(
    conn: psycopg.Connection, request: PageRequest, asked: int | None, notes: list[Note]
) -> _Placed:
    """Locate the quote in the stored text and pick the page; appends its notes to `notes`."""
    doc = request.document_id
    text_row = conn.execute(
        "SELECT text, text_sha256 FROM document_text WHERE document_id = %s", (doc,)
    ).fetchone()
    highlighted: Sequence[int] = ()
    part, parts, place, places = 1, 0, 1, 0
    if text_row is None:
        shown = asked or 1
        notes.append(Note(
            "not_read",
            "Документ ещё не прочитан: страницы показаны без выделения."
            f" Прочитать: `docreader read {doc}`.",
        ))
        return _Placed(shown, highlighted, "", part, parts, place, places)
    text, text_sha256 = text_row
    quote = request.quote
    stale = (
        quote is not None and quote.start is not None and quote.text_sha256 is not None
        and quote.text_sha256 != text_sha256
    )
    if stale:
        notes.append(Note("stale", _STALE))
    if quote is not None and quote.end is not None and stale and quote.end > len(text):
        shown = asked or request.open_page or 1
    else:
        spans = [
            (int(a), int(b), int(c), int(d))
            for a, b, c, d in conn.execute(
                "SELECT start, end_, page_number, line_index FROM text_span"
                " WHERE document_id = %s ORDER BY start",
                (doc,),
            )
        ]
        page_lines = {
            int(pg): {int(line["i"]) for line in lines}
            for pg, lines in conn.execute(
                "SELECT page_number, lines FROM page_text WHERE document_id = %s", (doc,)
            )
        }
        places_in_text: list[tuple[int, int]] | None
        if quote is None:
            places_in_text = None
        elif quote.phrase is not None:
            places_in_text = list(textnorm.locate(text, quote.phrase))
            if not places_in_text:  # a typed phrase in another case (Б1, 2026-11-30)
                places_in_text = _locate_ignoring_case(text, quote.phrase)
                if places_in_text:
                    notes.append(Note("case_ignored", CASE_IGNORED))
        else:
            assert quote.start is not None and quote.end is not None
            places_in_text = [(quote.start, quote.end)]
        placement = place_quote(
            places_in_text, spans, page_lines, text, place=request.place,
            part=request.part, page=asked, open_page=request.open_page,
        )
        shown = placement.page
        highlighted = placement.lines.get(shown, ())
        notes.extend(placement.notes)
        parts, places = len(placement.parts), placement.places
        part = request.part if parts else 1
        place = request.place if places else 1
    return _Placed(shown, highlighted, text_sha256, part, parts, place, places)


def _page_image(
    conn: psycopg.Connection,
    settings: Settings,
    doc: str,
    copy_path: str,
    placed: _Placed,
    image_dir: Path,
) -> Path:
    """The cached image of the shown page, drawn on first use."""
    shown, highlighted = placed.shown, placed.highlighted
    rotation, boxes = pageimage.line_boxes(conn, doc, shown, highlighted)
    turn_row = conn.execute(
        "SELECT turn FROM page_recognition WHERE document_id = %s AND page_number = %s",
        (doc, shown),
    ).fetchone()
    turn = int(turn_row[0]) if turn_row is not None else 0
    key = _image_key(placed.text_sha256, highlighted, turn, rotation)
    image_dir.mkdir(parents=True, exist_ok=True)
    path = image_dir / f"{doc}-p{shown}-{key}.png"
    if not path.exists():
        temporary = path.with_suffix(".tmp.png")
        with _PDFIUM_LOCK:
            pdf = pdfpages.open_pdf(copy_file(settings, copy_path))
            try:
                pageimage.render_page(
                    pdf, shown, rotation, boxes, temporary, dpi=pageimage.DPI, turn=turn
                )
            finally:
                pdf.close()
        os.replace(temporary, path)
    return path


def open_view(
    conn: psycopg.Connection,
    settings: Settings,
    request: PageRequest,
    *,
    image_dir: Path,
) -> PageView:
    """Place the quote, draw the shown page with its lines marked. Reads only."""
    doc = request.document_id
    row = conn.execute(
        "SELECT sha256, page_count, copy_path FROM document WHERE id = %s", (doc,)
    ).fetchone()
    if row is None:
        return _bare(doc, None, Note("document_missing", f"Документа {doc} нет в реестре."))
    sha256, page_count, copy_path = row
    state = copy_state(settings, {"sha256": sha256, "copy_path": copy_path})
    if state == "missing":
        return _bare(doc, page_count, Note(
            "file_missing", f"Исходный файл документа {doc} не найден в папке данных."
        ))
    if state == "changed":
        return _bare(doc, page_count, Note(
            "file_changed",
            f"Исходный файл документа {doc} изменён (SHA-256 не совпадает);"
            " проверить: `docreader verify`.",
        ))
    notes: list[Note] = []
    asked = request.page
    if asked is not None and asked > page_count:
        notes.append(Note(
            "page_out_of_range", out_of_range_text(page_count, asked)
        ))
        asked = request.open_page or 1
    placed = _place_in_text(conn, request, asked, notes)
    path = _page_image(conn, settings, doc, copy_path, placed, image_dir)
    return PageView(
        document_id=doc,
        page=placed.shown,
        page_count=page_count,
        image=path,
        highlighted=tuple(placed.highlighted),
        part=placed.part,
        parts=placed.parts,
        place=placed.place,
        places=placed.places,
        notes=tuple(notes),
    )
