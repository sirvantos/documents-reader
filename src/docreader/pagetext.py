"""Page text from PDFium chars: chars → segments → lines in reading order (R-2, R-3, R-8).

Pure functions work on simple records (`Char`), not on pypdfium2 objects; reading
PDFium is the thin function `read_page_chars`.

Coordinates are PDF page space, unrotated, as PDFium gives them:
a box is `(left, bottom, right, top)`.
"""

from __future__ import annotations

import ctypes
import math
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field

from docreader.config import ReadingSettings
from docreader.ocr import display_point, pdf_point
from docreader.textnorm import fix_recognized, normalize_chars

Box = tuple[float, float, float, float]  # (left, bottom, right, top)

ROLE_BODY = "body"
ROLE_ROTATED = "rotated"

SEGMENT_GAP_FACTOR = 1.5  # x gap above this many char heights starts a new segment
LINE_OVERLAP_SHARE = 0.5  # vertical overlap needed, share of the smaller height
DUPLICATE_MAX_OFFSET = 1.0  # pt; same char closer than this in x and y is fake bold
HYPHEN_MARKER = "\ufffe"  # PDFium's mark for a hyphen at a line end


@dataclass(frozen=True)
class Char:
    """One char of the PDFium text page."""

    text: str  # one code point
    box: Box
    angle: float = 0.0  # degrees, as FPDFText_GetCharAngle gives it
    generated: bool = False  # inserted by PDFium (spaces, line breaks)
    map_error: bool = False  # FPDFText_HasUnicodeMapError


@dataclass(frozen=True)
class Segment:
    """A run of chars on one line without a large horizontal gap."""

    text: str
    bbox: Box
    # Recognition confidence (scans only); None for PDF text.
    confidence: float | None = field(default=None, compare=False)


# Identity sentinel: "display_bbox was not passed" (NaN never equals a real box).
_NO_BOX: Box = (math.nan, math.nan, math.nan, math.nan)


@dataclass
class Line:
    """One line of the page; `to_json` gives the `page_text.lines` element (data-model)."""

    index: int
    text: str
    bbox: Box
    role: str = ROLE_BODY
    column: int | None = None
    table: dict | None = None
    segments: tuple[Segment, ...] = field(default=(), compare=False)
    # Box in display space (after /Rotate); `bbox` stays in unrotated PDF space.
    # When not given, it starts equal to `bbox` (see __post_init__).
    display_bbox: Box = field(default=_NO_BOX, compare=False)
    # Weakest recognition confidence of the line; None for PDF text.
    confidence: float | None = None

    def __post_init__(self) -> None:
        if self.display_bbox is _NO_BOX:
            self.display_bbox = self.bbox

    def to_json(self) -> dict:
        data = {
            "i": self.index,
            "text": self.text,
            "bbox": [round(v, 2) for v in self.bbox],
            "role": self.role,
            "column": self.column,
            "table": self.table,
        }
        if self.confidence is not None:
            data["confidence"] = self.confidence
        return data


def _line_text(raw: str) -> str:
    """Stored line text: R-5 normalization, PDFium's line-end hyphen mark shown as «-».

    The PDF shows a hyphen there; hyphenation (cleanup.py) treats both forms alike.
    """
    return normalize_chars(raw).replace(HYPHEN_MARKER, "-")


def _height(box: Box) -> float:
    return box[3] - box[1]


def _union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _collapse_spaces(text: str) -> str:
    return " ".join(text.split())


def _build_segments(chars: Sequence[Char]) -> list[Segment]:
    """Splits chars into segments: break on a large x gap or a line break char."""
    segments: list[Segment] = []
    parts: list[str] = []
    bbox: Box | None = None
    prev: Char | None = None  # last visible char of the current segment

    def flush() -> None:
        nonlocal parts, bbox, prev
        text = _collapse_spaces("".join(parts))
        if text and bbox is not None:
            segments.append(Segment(text, bbox))
        parts, bbox, prev = [], None, None

    for ch in chars:
        if ch.text in ("\r", "\n"):
            flush()
            continue
        if ch.text.isspace():
            parts.append(" ")
            continue
        if unicodedata.category(ch.text) == "Mn":
            # a combining mark belongs to its base char: never a gap or a jump back
            parts.append(ch.text)
            bbox = ch.box if bbox is None else _union(bbox, ch.box)
            continue
        if prev is not None:
            gap = ch.box[0] - prev.box[2]
            limit = SEGMENT_GAP_FACTOR * max(_height(ch.box), _height(prev.box))
            # a char that starts left of the previous one is a jump back: new segment
            if gap > limit or ch.box[0] < prev.box[0]:
                flush()
        parts.append(ch.text)
        bbox = ch.box if bbox is None else _union(bbox, ch.box)
        prev = ch
    flush()
    return segments


def _drop_duplicate_chars(chars: Sequence[Char]) -> list[Char]:
    """Drops fake-bold duplicates: a char with the same text as an already kept one,
    within `DUPLICATE_MAX_OFFSET` in both left and bottom. Whitespace is never dropped.

    Kept chars sit in a grid of 1 pt cells keyed by (text, int(left), int(bottom)),
    so each char checks only the 3x3 neighbour cells.
    """
    grid: dict[tuple[str, int, int], list[tuple[float, float]]] = {}
    kept: list[Char] = []
    for ch in chars:
        if ch.text.isspace():
            kept.append(ch)
            continue
        left, bottom = ch.box[0], ch.box[1]
        cx, cy = math.floor(left), math.floor(bottom)
        duplicate = any(
            abs(left - kl) < DUPLICATE_MAX_OFFSET and abs(bottom - kb) < DUPLICATE_MAX_OFFSET
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for kl, kb in grid.get((ch.text, cx + dx, cy + dy), ())
        )
        if duplicate:
            continue
        grid.setdefault((ch.text, cx, cy), []).append((left, bottom))
        kept.append(ch)
    return kept


def _same_line(a: Box, b: Box) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    smaller = min(_height(a), _height(b))
    return smaller > 0 and overlap >= LINE_OVERLAP_SHARE * smaller


def build_lines(chars: Sequence[Char]) -> list[Line]:
    """Chars → segments → lines, top to bottom; indices from 0.

    Line text is normalized (R-5); a line that is empty afterwards is dropped.
    """
    return _group_lines(_build_segments(_drop_duplicate_chars(chars)))


def _min_confidence(segments: Sequence[Segment]) -> float | None:
    values = [s.confidence for s in segments if s.confidence is not None]
    return min(values) if values else None


def _group_lines(segments: Sequence[Segment]) -> list[Line]:
    """Segments → lines by vertical overlap, top to bottom, segments left to right.

    Shared by PDF chars and recognised fragments. Empty lines are dropped.
    """
    groups: list[list[Segment]] = []
    boxes: list[Box] = []
    for seg in sorted(segments, key=lambda s: (-s.bbox[3], s.bbox[0])):
        for k, box in enumerate(boxes):
            if _same_line(box, seg.bbox):
                groups[k].append(seg)
                boxes[k] = _union(box, seg.bbox)
                break
        else:
            groups.append([seg])
            boxes.append(seg.bbox)
    order = sorted(range(len(groups)), key=lambda k: (-boxes[k][3], boxes[k][0]))
    lines: list[Line] = []
    for k in order:
        members = tuple(sorted(groups[k], key=lambda s: s.bbox[0]))
        text = _line_text(" ".join(s.text for s in members))
        if not text:
            continue
        lines.append(
            Line(
                index=len(lines),
                text=text,
                bbox=boxes[k],
                segments=members,
                confidence=_min_confidence(members),
            )
        )
    return lines


def read_page_chars(pdf_page) -> list[Char]:
    """All chars of a pypdfium2 page via the raw PDFium API; every handle is closed."""
    import pypdfium2.raw as raw

    textpage = raw.FPDFText_LoadPage(pdf_page.raw)
    if not textpage:
        return []
    chars: list[Char] = []
    try:
        left, right = ctypes.c_double(), ctypes.c_double()
        bottom, top = ctypes.c_double(), ctypes.c_double()
        for i in range(raw.FPDFText_CountChars(textpage)):
            code = raw.FPDFText_GetUnicode(textpage, i)
            if code == 0 or 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
                continue
            if code == 0x02:  # PDFium's other form of the line-end hyphen mark
                code = ord(HYPHEN_MARKER)
            if not raw.FPDFText_GetCharBox(
                textpage,
                i,
                ctypes.byref(left),
                ctypes.byref(right),
                ctypes.byref(bottom),
                ctypes.byref(top),
            ):
                continue
            chars.append(
                Char(
                    text=chr(code),
                    box=(left.value, bottom.value, right.value, top.value),
                    angle=math.degrees(raw.FPDFText_GetCharAngle(textpage, i)),
                    generated=bool(raw.FPDFText_IsGenerated(textpage, i)),
                    map_error=bool(raw.FPDFText_HasUnicodeMapError(textpage, i)),
                )
            )
    finally:
        raw.FPDFText_ClosePage(textpage)
    return chars


# --- layout: rotation, two columns, ruled tables (R-3, R-8) ---------------------------------

RULE_MAX_THICKNESS = 2.0  # pt; a thinner path object is a ruling line
RULE_MIN_LENGTH = 2.0  # pt; a shorter path piece is not a ruling segment
COORD_TOLERANCE = 1.5  # pt; grid coordinates closer than this are one line
JOIN_TOLERANCE = 2.0  # pt; rules this close to each other's span intersect


@dataclass(frozen=True)
class Rule:
    """One horizontal or vertical ruling segment in PDF page space."""

    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class PageLayout:
    lines: list[Line]  # reading order, indices 0..n-1
    rotated_lines: int = 0
    unresolved_lines: int = 0
    has_table: bool = False
    ends_in_columns: bool = False


def _map_box(box: Box, fn) -> Box:
    points = [fn(x, y) for x in (box[0], box[2]) for y in (box[1], box[3])]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _chars_to_display(
    chars: Sequence[Char], rotation: int, width: float, height: float
) -> list[Char]:
    if rotation == 0:
        return list(chars)
    return [
        Char(
            ch.text,
            _map_box(ch.box, lambda x, y: display_point(x, y, rotation, width, height)),
            angle=ch.angle,
            generated=ch.generated,
            map_error=ch.map_error,
        )
        for ch in chars
    ]


def _rotated_keys(chars: Sequence[Char], rotation: int, min_angle: float) -> list[int | None]:
    """Per char: None for text that reads normally on the display, else its display angle
    in whole degrees. Angles are clockwise, as FPDFText_GetCharAngle gives them, so the
    display angle is `(char angle + /Rotate) mod 360`. Chars generated by PDFium follow
    the char before them (the one after for a leading run)."""
    keys: list[int | None] = [None] * len(chars)
    known = [False] * len(chars)
    for i, ch in enumerate(chars):
        if ch.generated:
            continue
        known[i] = True
        angle = (ch.angle + rotation) % 360
        if min(angle, 360 - angle) > min_angle:
            keys[i] = round(angle) % 360
    last: int | None = None
    seen = False
    for i in range(len(chars)):
        if known[i]:
            last, seen = keys[i], True
        elif seen:
            keys[i] = last
    following: int | None = None
    for i in range(len(chars) - 1, -1, -1):
        if known[i]:
            following = keys[i]
        elif not seen or all(not known[k] for k in range(i)):
            keys[i] = following
    return keys


def _turn(box: Box, degrees: float) -> Box:
    """Bounding box of `box` turned counter-clockwise by `degrees` around the origin."""
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    return _map_box(box, lambda x, y: (x * c - y * s, x * s + y * c))


def _rotated_lines(chars: Sequence[Char], angle: int) -> list[tuple[Line, Box]]:
    """Lines of text turned by the clockwise display `angle`: the chars are turned back so
    the text reads left to right, lines are built, and their boxes turned into display space."""
    back = angle  # a counter-clockwise turn by `angle` undoes a clockwise turn by `angle`
    flat = [
        Char(ch.text, _turn(ch.box, back), generated=ch.generated, map_error=ch.map_error)
        for ch in chars
    ]
    return [(line, _turn(line.bbox, -back)) for line in build_lines(flat)]


def _distinct(values: Sequence[float]) -> list[float]:
    merged: list[float] = []
    for v in sorted(values):
        if merged and v - merged[-1] <= COORD_TOLERANCE:
            continue
        merged.append(v)
    return merged


@dataclass
class _Table:
    box: Box  # display space
    xs: list[float]  # vertical grid coordinates, ascending
    ys: list[float]  # horizontal grid coordinates, ascending

    def contains(self, x: float, y: float) -> bool:
        return (
            self.box[0] - COORD_TOLERANCE <= x <= self.box[2] + COORD_TOLERANCE
            and self.box[1] - COORD_TOLERANCE <= y <= self.box[3] + COORD_TOLERANCE
        )

    def cell(self, x: float, y: float) -> tuple[int, int]:
        """(row from the top, cell from the left) of the grid cell holding the point."""
        rows, cols = len(self.ys) - 1, len(self.xs) - 1
        col = min(max(bisect_right(self.xs, x) - 1, 0), cols - 1)
        row_from_bottom = min(max(bisect_right(self.ys, y) - 1, 0), rows - 1)
        return rows - 1 - row_from_bottom, col


def _find_tables(rules: Sequence[Rule], rotation: int, width: float, height: float) -> list[_Table]:
    """Grids of intersecting ruling lines in display space (R-8): at least three vertical and
    two horizontal lines (1 x 2 cells and up) form a table."""
    horizontal: list[tuple[float, float, float]] = []  # (y, x0, x1)
    vertical: list[tuple[float, float, float]] = []  # (x, y0, y1)
    for rule in rules:
        x0, y0 = display_point(rule.x0, rule.y0, rotation, width, height)
        x1, y1 = display_point(rule.x1, rule.y1, rotation, width, height)
        if abs(y1 - y0) <= abs(x1 - x0):
            horizontal.append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
        else:
            vertical.append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))
    nodes = [("h", i) for i in range(len(horizontal))] + [("v", i) for i in range(len(vertical))]
    parent = {node: node for node in nodes}

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for hi, (y, hx0, hx1) in enumerate(horizontal):
        for vi, (x, vy0, vy1) in enumerate(vertical):
            if (
                hx0 - JOIN_TOLERANCE <= x <= hx1 + JOIN_TOLERANCE
                and vy0 - JOIN_TOLERANCE <= y <= vy1 + JOIN_TOLERANCE
            ):
                parent[find(("h", hi))] = find(("v", vi))
    components: dict[tuple[str, int], list[tuple[str, int]]] = {}
    for node in nodes:
        components.setdefault(find(node), []).append(node)
    tables: list[_Table] = []
    for members in components.values():
        hs = [horizontal[i] for kind, i in members if kind == "h"]
        vs = [vertical[i] for kind, i in members if kind == "v"]
        ys = _distinct([h[0] for h in hs])
        xs = _distinct([v[0] for v in vs])
        if len(xs) < 3 or len(ys) < 2:
            continue
        box = (xs[0], ys[0], xs[-1], ys[-1])
        tables.append(_Table(box, xs, ys))
    tables.sort(key=lambda t: (-t.box[3], t.box[0]))
    return tables


# A clause or list number at the start of a line: «5.2.», «3)», «а)».
_CLAUSE_NUMBER = re.compile(r"^(\d+(\.\d+)*\.?|\d+\)|[а-яё]\))$")


def _wide_gap(line: Line, settings: ReadingSettings) -> float:
    """The narrowest gap that separates parts of a line.

    Narrower gaps are word spaces: justified text stretches them to one or two line
    heights, far beyond the char-height gap that splits segments (real contracts,
    2026-11-18). The line height stands for the font size.
    """
    return max(settings.column_min_gap, settings.wide_gap_factor * _height(line.display_bbox))


def _parts(line: Line, settings: ReadingSettings) -> list[tuple[Segment, ...]]:
    """The line's segments grouped into parts separated by wide gaps, left to right.

    A leading clause number stays with the text after it («5.2.» + tab + text is one
    part): numbered clauses with a tab at the same position are not two columns.
    """
    if not line.segments:
        return []
    min_gap = _wide_gap(line, settings)
    parts: list[list[Segment]] = [[line.segments[0]]]
    for seg in line.segments[1:]:
        if seg.bbox[0] - parts[-1][-1].bbox[2] >= min_gap:
            parts.append([seg])
        else:
            parts[-1].append(seg)
    first = parts[0]
    if len(parts) >= 2 and len(first) == 1 and _CLAUSE_NUMBER.match(first[0].text.strip()):
        parts[1] = first + parts[1]
        del parts[0]
    return [tuple(part) for part in parts]


def _gap_position(line: Line, settings: ReadingSettings) -> float | None:
    """Left edge of the right part when the line has exactly two parts."""
    parts = _parts(line, settings)
    if len(parts) != 2:
        return None
    return parts[1][0].bbox[0]


def layout_page(
    chars: Sequence[Char],
    *,
    rotation: int,
    width: float,
    height: float,
    rules: Sequence[Rule],
    settings: ReadingSettings,
    continues_columns: bool = False,
) -> PageLayout:
    """Chars → lines in reading order with roles, columns and table cells (R-3, R-8).

    `width` and `height` are the unrotated page box. Line `bbox` is unrotated PDF space,
    `display_bbox` and the segments are display space.
    """

    def to_pdf(box: Box) -> Box:
        return _map_box(box, lambda x, y: pdf_point(x, y, rotation, width, height))

    disp_h = width if rotation in (90, 270) else height

    keys = _rotated_keys(chars, rotation, settings.rotated_min_angle)
    display = _chars_to_display(chars, rotation, width, height)
    normal = [ch for ch, k in zip(display, keys, strict=True) if k is None]
    lines = build_lines(normal)
    for line in lines:
        line.display_bbox = line.bbox
        line.bbox = to_pdf(line.bbox)

    turned: list[Line] = []
    for angle in sorted({k for k in keys if k is not None}):
        group = [ch for ch, k in zip(display, keys, strict=True) if k == angle]
        for line, disp_box in _rotated_lines(group, angle):
            turned.append(
                Line(
                    index=0,
                    text=line.text,
                    bbox=to_pdf(disp_box),
                    role=ROLE_ROTATED,
                    display_bbox=disp_box,
                )
            )

    tables = _find_tables(rules, rotation, width, height)
    table_of: list[int | None] = []
    for line in lines:
        box = line.display_bbox
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        table_of.append(next((k for k, t in enumerate(tables) if t.contains(cx, cy)), None))

    ordered, unresolved, ends_in_columns = _arrange(
        lines, table_of, tables, disp_h, settings, continues_columns, to_pdf
    )

    ordered.extend(turned)
    for n, line in enumerate(ordered):
        line.index = n
    return PageLayout(
        lines=ordered,
        rotated_lines=len(turned),
        unresolved_lines=unresolved,
        has_table=bool(tables),
        ends_in_columns=ends_in_columns,
    )


def _arrange(
    lines: Sequence[Line],
    table_of: Sequence[int | None],
    tables: Sequence[_Table],
    disp_h: float,
    settings: ReadingSettings,
    continues_columns: bool,
    to_pdf,
) -> tuple[list[Line], int, bool]:
    """Lines in display order → reading order (columns, table cells), the count of
    lines with several parts left unresolved, and whether the page ends in columns.
    Shared by PDF text and recognised text."""
    areas = _column_areas(lines, table_of, disp_h, settings, continues_columns)
    area_at = {start: (end, anchor) for start, end, anchor in areas}
    in_area = {i for start, end, _anchor in areas for i in range(start, end)}

    ordered: list[Line] = []
    emitted_tables: set[int] = set()
    i = 0
    while i < len(lines):
        k = table_of[i]
        if i in area_at:
            end, anchor = area_at[i]
            for side in (0, 1):
                for line in lines[i:end]:
                    part = _column_part(line, side, anchor, settings, to_pdf)
                    if part is not None:
                        ordered.append(part)
            i = end
            continue
        if k is not None:
            if k not in emitted_tables:
                emitted_tables.add(k)
                members = [line for line, kk in zip(lines, table_of, strict=True) if kk == k]
                ordered.extend(_table_lines(members, k, tables[k], to_pdf))
            i += 1
            continue
        ordered.append(lines[i])
        i += 1

    multi_part = [
        i
        for i, line in enumerate(lines)
        if len(_parts(line, settings)) >= 2 and i not in in_area and table_of[i] is None
    ]
    # rows of a table without rules are read row by row: their order is known (T058)
    unresolved = len(multi_part) - len(_table_rows(lines, multi_part, settings))
    band = disp_h * settings.header_band
    # the last body line: single lines of the footer band after the area do not count
    last = len(lines) - 1
    while last > 0 and lines[last].display_bbox[1] <= band and last not in in_area:
        last -= 1
    ends_in_columns = last in in_area
    return ordered, unresolved, ends_in_columns


def _table_rows(
    lines: Sequence[Line], candidates: Sequence[int], settings: ReadingSettings
) -> set[int]:
    """Lines among `candidates` (several parts, outside column areas and tables) that are
    rows of a table without rules: at least half of the places where the line splits
    into parts match, within `column_gap_tolerance`, a split of another such line.

    Measured on the samples (2026-11-22): spec tables, signature sheets, calendar plans
    and estimates gave 101 of 107 reading_order_unknown flags on scans; their rows read
    row by row in the right order. A two-column text with the same split on three or
    more lines in a row is a column area already and never gets here.
    """
    cuts = {
        i: [part[0].bbox[0] for part in _parts(lines[i], settings)[1:]] for i in candidates
    }
    tolerance = settings.column_gap_tolerance
    rows: set[int] = set()
    for i, own in cuts.items():
        for j, other in cuts.items():
            if j == i:
                continue
            hits = sum(1 for x in own if any(abs(x - y) <= tolerance for y in other))
            if hits and 2 * hits >= len(own):
                rows.add(i)
                break
    return rows


def lines_from_recognized(
    lines: Sequence[dict],
    *,
    rotation: int,
    width: float,
    height: float,
    settings: ReadingSettings,
    continues_columns: bool = False,
    turn: int = 0,
) -> PageLayout:
    """Stored recognition lines (`text`, `bbox` in unrotated PDF space, `confidence`)
    → lines in reading order, the same column rules as PDF text (R-7). No rules are
    read from a scan, so there are no tables.

    `turn` is `page_recognition.turn`: the clockwise turn recognition gave the rendered
    page to read it upright. Lines are grouped and ordered on the upright page — /Rotate
    and the turn together — so the lines of a picture lying sideways are not merged
    side by side (found by feature 12b). `display_bbox` is a box of that upright page.
    """
    upright = (rotation + turn) % 360

    def to_pdf(box: Box) -> Box:
        return _map_box(box, lambda x, y: pdf_point(x, y, upright, width, height))

    disp_h = width if upright in (90, 270) else height
    segments: list[Segment] = []
    for item in lines:
        text = _line_text(fix_recognized(_collapse_spaces(item["text"])))
        if not text:
            continue
        left, bottom, right, top = item["bbox"]
        box = _map_box(
            (left, bottom, right, top),
            lambda x, y: display_point(x, y, upright, width, height),
        )
        segments.append(Segment(text, box, confidence=item.get("confidence")))
    display_lines = _group_lines(segments)
    for line in display_lines:
        line.display_bbox = line.bbox
        line.bbox = to_pdf(line.bbox)
    ordered, unresolved, ends_in_columns = _arrange(
        display_lines, [None] * len(display_lines), [], disp_h, settings, continues_columns, to_pdf
    )
    for n, line in enumerate(ordered):
        line.index = n
    return PageLayout(
        lines=ordered,
        unresolved_lines=unresolved,
        has_table=False,
        ends_in_columns=ends_in_columns,
    )


# pt: a right segment this close to the cut of an area is the right column whatever the gap
CUT_ALIGN_TOLERANCE = 3.0


def _cut_at(line: Line, anchor: float, settings: ReadingSettings) -> bool:
    """Two segments and the right one at the cut of the area.

    Inside a two-column area the left text may run close to the right column: the gap
    is then below the wide gap of `_parts`, yet the right segment starts at the cut —
    either at least `column_min_gap` away, or flush with the cut (± 3 pt) at any gap:
    in signature blocks the left text comes to 12 pt of the right column (real
    contracts, 2026-11-18). Justified text has many segments, so it never matches.
    """
    if len(line.segments) != 2:
        return False
    left, right = line.segments
    shift = abs(right.bbox[0] - anchor)
    if shift <= CUT_ALIGN_TOLERANCE:
        return True
    return (
        shift <= settings.column_gap_tolerance
        and right.bbox[0] - left.bbox[2] >= settings.column_min_gap
    )


def _area_parts(line: Line, anchor: float, settings: ReadingSettings) -> list[tuple[Segment, ...]]:
    """`_parts` of a line of a two-column area, split at the cut when `_cut_at`."""
    parts = _parts(line, settings)
    if len(parts) == 1 and _cut_at(line, anchor, settings):
        return [(line.segments[0],), (line.segments[1],)]
    return parts


def _one_side(
    line: Line, previous: Line, anchor: float, left_edge: float, settings: ReadingSettings
) -> bool:
    """A line of one column only, right below the previous line of the area.

    In a signature block a column often has a line more than the other one: its row
    holds a single part, flush with the left column or starting at the right one.
    """
    if len(_parts(line, settings)) != 1:
        return False
    box, above = line.display_bbox, previous.display_bbox
    if above[1] - box[3] > _height(box):  # more than a line of space: not the same block
        return False
    tolerance = settings.column_gap_tolerance
    if abs(box[0] - anchor) <= tolerance:
        return True
    return abs(box[0] - left_edge) <= tolerance and box[2] <= anchor - settings.column_min_gap


def _column_areas(
    lines: Sequence[Line],
    table_of: Sequence[int | None],
    disp_h: float,
    settings: ReadingSettings,
    continues: bool,
) -> list[tuple[int, int, float]]:
    """`[start, end)` and the left edge of the right column of two-column areas (R-3 p. 4-5).

    An area is a run of lines with two parts and the cut at one x; lines of one column
    only (`_one_side`) continue the run but do not count toward `column_min_lines`.
    """
    n = len(lines)
    positions = [
        None if table_of[i] is not None else _gap_position(lines[i], settings)
        for i in range(n)
    ]

    cut_lines: set[int] = set()  # one-part lines split at the cut of their area

    def run_end(start: int, anchor: float) -> int:
        left_edge = lines[start].display_bbox[0]
        end = start + 1
        while end < n:
            position = positions[end]
            if position is None:
                if table_of[end] is not None:
                    break
                if _cut_at(lines[end], anchor, settings):
                    cut_lines.add(end)
                elif not _one_side(lines[end], lines[end - 1], anchor, left_edge, settings):
                    break
            elif abs(position - anchor) > settings.column_gap_tolerance:
                break
            end += 1
        return end

    def two_part(start: int, end: int) -> int:
        return sum(
            1 for j in range(start, end) if positions[j] is not None or j in cut_lines
        )

    areas: list[tuple[int, int, float]] = []
    i = 0
    if continues:
        # the area starts at the first line, past single lines of the running header band
        top_limit = disp_h * (1 - settings.header_band)
        for first in range(n):
            first_position = positions[first]
            if first_position is not None:
                areas.append((first, run_end(first, first_position), first_position))
                i = areas[0][1]
                break
            if lines[first].display_bbox[3] < top_limit:
                break
    while i < n:
        position = positions[i]
        if position is None:
            i += 1
            continue
        end = run_end(i, position)
        if two_part(i, end) >= settings.column_min_lines:
            areas.append((i, end, position))
            i = end
        else:
            i += 1
    return areas


def _column_part(
    line: Line, side: int, anchor: float, settings: ReadingSettings, to_pdf
) -> Line | None:
    parts = _area_parts(line, anchor, settings)
    if len(parts) == 1:  # a line of one column only (`_one_side`)
        line_side = 1 if parts[0][0].bbox[0] >= anchor - settings.column_gap_tolerance else 0
        if line_side != side:
            return None
        part = parts[0]
    else:
        part = parts[side]
    text = _line_text(" ".join(s.text for s in part))
    if not text:
        return None
    box = part[0].bbox
    for s in part[1:]:
        box = _union(box, s.bbox)
    return Line(
        index=0,
        text=text,
        bbox=to_pdf(box),
        column=side + 1,
        segments=part,
        display_bbox=box,
        confidence=_min_confidence(part),
    )


def _table_lines(members: Sequence[Line], t: int, table: _Table, to_pdf) -> list[Line]:
    """Cell lines of one table: row by row, cell by cell, lines of a cell top to bottom.
    A page line is cut at the cell borders; its parts inside one cell are joined."""
    parts: dict[tuple[int, int, int], list[Segment]] = {}
    for order, line in enumerate(members):
        segments = line.segments or (Segment(line.text, line.display_bbox),)
        for seg in segments:
            cx, cy = (seg.bbox[0] + seg.bbox[2]) / 2, (seg.bbox[1] + seg.bbox[3]) / 2
            row, cell = table.cell(cx, cy)
            parts.setdefault((row, cell, order), []).append(seg)
    result: list[Line] = []
    for (row, cell, _order), segs in sorted(parts.items()):
        text = _line_text(" ".join(s.text for s in segs))
        if not text:
            continue
        box = segs[0].bbox
        for s in segs[1:]:
            box = _union(box, s.bbox)
        result.append(
            Line(
                index=0,
                text=text,
                bbox=to_pdf(box),
                table={"t": t, "row": row, "cell": cell},
                segments=tuple(segs),
                display_bbox=box,
            )
        )
    return result


# --- ruling lines from path objects (R-8) -------------------------------------------------


def _path_rules(obj, matrices) -> list[Rule]:
    """Horizontal and vertical segments of one path object in page space."""
    import pypdfium2.raw as raw

    from docreader.pdfpages import _apply, _transform_rect

    left, bottom, right, top = _transform_rect(obj.get_bounds(), matrices)
    width, height = right - left, top - bottom
    if height <= RULE_MAX_THICKNESS < width:
        y = (bottom + top) / 2
        return [Rule(left, y, right, y)]
    if width <= RULE_MAX_THICKNESS < height:
        x = (left + right) / 2
        return [Rule(x, bottom, x, top)]
    if width <= RULE_MAX_THICKNESS and height <= RULE_MAX_THICKNESS:
        return []
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    drawn = raw.FPDFPath_GetDrawMode(obj.raw, ctypes.byref(fill), ctypes.byref(stroke))
    if not drawn or not stroke.value:
        return []  # a filled area (cell background) is not a ruling
    count = raw.FPDFPath_CountSegments(obj.raw)
    if count <= 0:
        return [
            Rule(left, bottom, right, bottom),
            Rule(left, top, right, top),
            Rule(left, bottom, left, top),
            Rule(right, bottom, right, top),
        ]
    object_matrix = tuple(obj.get_matrix().get())
    chain = [object_matrix, *matrices]

    def point(segment) -> tuple[float, float]:
        x, y = ctypes.c_float(), ctypes.c_float()
        raw.FPDFPathSegment_GetPoint(segment, ctypes.byref(x), ctypes.byref(y))
        px, py = x.value, y.value
        for m in chain:
            px, py = _apply(m, px, py)
        return px, py

    rules: list[Rule] = []

    def add(a: tuple[float, float], b: tuple[float, float]) -> None:
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if dy <= RULE_MAX_THICKNESS / 2 and dx > RULE_MIN_LENGTH:
            rules.append(Rule(a[0], a[1], b[0], b[1]))
        elif dx <= RULE_MAX_THICKNESS / 2 and dy > RULE_MIN_LENGTH:
            rules.append(Rule(a[0], a[1], b[0], b[1]))

    current: tuple[float, float] | None = None
    start: tuple[float, float] | None = None
    for i in range(count):
        segment = raw.FPDFPath_GetPathSegment(obj.raw, i)
        if not segment:
            continue
        kind = raw.FPDFPathSegment_GetType(segment)
        if kind == raw.FPDF_SEGMENT_MOVETO:
            current = start = point(segment)
        elif kind == raw.FPDF_SEGMENT_LINETO:
            nxt = point(segment)
            if current is not None:
                add(current, nxt)
            current = nxt
        else:  # a curve: no ruling
            current = point(segment)
        if raw.FPDFPathSegment_GetClose(segment) and current is not None and start is not None:
            add(current, start)
            current = start
    return rules


def read_page_rules(pdf_page) -> list[Rule]:
    """Ruling segments of the page: path objects (also inside forms) as H/V segments in
    page space; form matrices are applied as in `pdfpages._page_metrics`."""
    import pypdfium2.raw as raw

    from docreader.pdfpages import MAX_OBJECT_DEPTH

    rules: list[Rule] = []
    form_stack: list[tuple[float, ...]] = []
    for obj in pdf_page.get_objects(max_depth=MAX_OBJECT_DEPTH):
        del form_stack[obj.level :]
        if obj.type == raw.FPDF_PAGEOBJ_FORM:
            form_stack.append(tuple(obj.get_matrix().get()))
        elif obj.type == raw.FPDF_PAGEOBJ_PATH:
            rules.extend(_path_rules(obj, list(reversed(form_stack))))
    return rules
