"""The blind control of the gold set (feature 02, research R-10).

A few documents are marked from an empty template before their review cards are shown.
The report compares those blind values with the values set by the review afterwards:
how often the review confirmed a system value that the blind marking disagrees with.
Pure functions first; the pick and the load, which use the database, come below them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg

from docreader import catalog, evaluation, gold, outcomes, values
from docreader.config import new_file_path, relative_label
from docreader.errors import UserError
from docreader.gold import SYSTEM_CONFIRMED_PATHS, GoldPath, GoldState
from docreader.outcomes import BlindOutcome, EvalStage, GoldValue
from docreader.runs import code_version
from docreader.values import same_value


@dataclass(frozen=True)
class BlindPair:
    """A pair of a blind document: its blind value, its reviewed value and whether the
    reviewed value was loaded after the blind marking."""

    document_id: str
    field: str
    blind: GoldValue | None
    reviewed: GoldValue | None
    path: GoldPath | None
    after_blind: bool


def _same(field: catalog.CatalogField, a: GoldValue, b: GoldValue) -> bool:
    if a.state is not b.state:
        return False
    if a.state is GoldState.ABSENT:
        return True
    return any(same_value(field, x, y) for x in a.normalized for y in b.normalized)


def blind_outcome(field: catalog.CatalogField, pair: BlindPair) -> BlindOutcome | None:
    """The outcome of a pair, or None when its review came before the blind marking (such
    a review could not be blind to nothing, but it is not the test of the review)."""
    if pair.blind is None:
        return BlindOutcome.REVIEWED_ONLY if pair.reviewed is not None else None
    if pair.reviewed is None:
        return BlindOutcome.BLIND_ONLY
    if not pair.after_blind:
        return None
    return BlindOutcome.SAME if _same(field, pair.blind, pair.reviewed) else BlindOutcome.DIFFERS


@dataclass(frozen=True)
class BlindTotals:
    pairs: int  # counted pairs
    not_reviewed: int  # reviewed before the blind marking, not counted
    same: int
    differs: int
    blind_only: int
    reviewed_only: int
    confirmed_pairs: int  # compared pairs whose review confirmed a system value
    confirmed_differs: int  # … of them differing from the blind value

    def as_dict(self) -> dict[str, int]:
        return {
            "pairs": self.pairs, "not_reviewed": self.not_reviewed, "same": self.same,
            "differs": self.differs, "blind_only": self.blind_only,
            "reviewed_only": self.reviewed_only, "confirmed_pairs": self.confirmed_pairs,
            "confirmed_differs": self.confirmed_differs,
        }


def _confirmed(pair: BlindPair, outcome: BlindOutcome) -> bool:
    """A compared pair whose reviewed value confirmed a system value (the SC-004 figure)."""
    return outcome in (BlindOutcome.SAME, BlindOutcome.DIFFERS) and (
        pair.path in SYSTEM_CONFIRMED_PATHS
    )


def blind_totals(pairs: Sequence[BlindPair]) -> BlindTotals:
    counts = dict.fromkeys(BlindOutcome, 0)
    not_reviewed = confirmed = confirmed_differs = 0
    for pair in pairs:
        outcome = blind_outcome(catalog.field(pair.field), pair)
        if outcome is None:
            not_reviewed += 1
            continue
        counts[outcome] += 1
        if _confirmed(pair, outcome):
            confirmed += 1
            confirmed_differs += outcome is BlindOutcome.DIFFERS
    return BlindTotals(
        sum(counts.values()), not_reviewed, counts[BlindOutcome.SAME],
        counts[BlindOutcome.DIFFERS], counts[BlindOutcome.BLIND_ONLY],
        counts[BlindOutcome.REVIEWED_ONLY], confirmed, confirmed_differs,
    )


# --- the pick of documents (research R-10) ----------------------------------------------------

PICK_COUNT = 5


def _even(items: Sequence[str], n: int) -> list[str]:
    """`n` items of a sorted list at an even step, starting with the first one."""
    if n <= 0:
        return []
    return [items[i * len(items) // n] for i in range(n)]


def pick(docs: list[dict[str, Any]], count: int = PICK_COUNT) -> list[str]:
    """One text-layer document first (if any), then scans at an even step; too few scans
    are filled with other text-layer documents. The first text-layer id comes first, the
    rest sorted; fewer documents than `count` give all of them, sorted."""
    ids = sorted(str(d["document_id"]) for d in docs)
    if len(ids) <= count:
        return ids
    layer = sorted(str(d["document_id"]) for d in docs if d["text_layer"])
    scans = sorted(str(d["document_id"]) for d in docs if not d["text_layer"])
    head = layer[:1]
    need = count - len(head)
    if len(scans) >= need:
        rest = _even(scans, need)
    else:
        rest = scans + _even(layer[1:], need - len(scans))
    return head + sorted(rest)


@dataclass(frozen=True)
class PickReport:
    documents: list[str]
    text_layer: list[str]
    template: str  # relative to the data folder


def candidates(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Documents with results of feature 05; `text_layer`: has a page of kind `text`."""
    rows = conn.execute(
        "SELECT d.id, EXISTS (SELECT 1 FROM page p WHERE p.document_id = d.id"
        " AND p.kind = 'text') FROM document d"
        " WHERE EXISTS (SELECT 1 FROM field_value f WHERE f.document_id = d.id) ORDER BY d.id"
    ).fetchall()
    return [{"document_id": doc, "text_layer": layer, "state": ""} for doc, layer in rows]


def picked(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT document_id FROM blind_pick ORDER BY 1")]


def run_pick(
    conn: psycopg.Connection, data_dir: Path, *, again: bool, now: datetime | None = None
) -> PickReport:
    """Pick (or keep) the blind documents and write the blind template for them."""
    documents = picked(conn)
    if again or not documents:
        documents = pick(candidates(conn))
        if not documents:
            raise UserError(
                "Нет документов с результатами извлечения: сначала docreader extract"
            )
        with conn.transaction():
            conn.execute("DELETE FROM blind_pick")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO blind_pick (document_id) VALUES (%s)", [(d,) for d in documents]
                )
    layer = {c["document_id"] for c in candidates(conn) if c["text_layer"]}
    path = new_file_path(data_dir, None, "blind", now)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gold.write_template(catalog.PROTOTYPE, documents))
    return PickReport(
        documents, [d for d in documents if d in layer], relative_label(path, data_dir)
    )


def parse_blind_file(
    conn: psycopg.Connection, data: bytes
) -> gold.ParsedGold:
    """A filled blind template: rows of documents that were not picked are skipped."""
    documents = picked(conn)
    if not documents:
        raise UserError("Слепой контроль не начат: сначала docreader eval blind pick")
    return gold.parse_template(data, set(documents), kind=gold.LoadKind.BLIND)


# --- the blind report (research R-10) -----------------------------------------------------


@dataclass(frozen=True)
class BlindReport:
    record: int
    totals: BlindTotals
    review_file: str

    def to_json(self) -> dict[str, Any]:
        return {"record": self.record, **self.totals.as_dict(), "review_file": self.review_file}


def current_value(
    field: catalog.CatalogField, state: str, texts: Sequence[str], stored: Sequence[str]
) -> GoldValue:
    """A stored value with its texts normalized again by the current code.

    Analyst's measurement, record 27 (2026-11-27): the blind values had been loaded before
    later fixes of the normalization, so they differed from the gold set only in form. A text
    the current code cannot read keeps its stored form.
    """
    if GoldState(state) is not GoldState.VALUE or not texts:
        return GoldValue(GoldState(state), tuple(stored))
    try:
        return GoldValue(
            GoldState.VALUE, tuple(values.normalize_field(field, t) for t in texts)
        )
    except ValueError:
        return GoldValue(GoldState.VALUE, tuple(stored))


def _shown(state: str | None, texts: Sequence[str] | None) -> str:
    if state is None:
        return ""
    return (
        evaluation.ABSENT_WORD
        if state == GoldState.ABSENT.value
        else evaluation.GOLD_SEPARATOR.join(texts or ())
    )


def blind_report(conn: psycopg.Connection, data_dir: Path, label: str) -> BlindReport:
    """Compare the blind values with the reviewed ones and write a `gold_blind` record.

    Pairs: every pair of a picked document that has a blind or a gold value. A reviewed
    value counts only when it was loaded after the blind marking of its pair; the earlier
    ones are «not reviewed» and stay out of the cases.
    """
    rows = conn.execute(
        "SELECT p.document_id, f.field, b.state, b.values_normalized, b.values_text, b.load_id,"
        " g.state, g.values_normalized, g.values_text, g.path, g.load_id"
        " FROM blind_pick p"
        " JOIN LATERAL (SELECT field FROM gold_blind WHERE document_id = p.document_id"
        "  UNION SELECT field FROM gold_field WHERE document_id = p.document_id) f ON true"
        " LEFT JOIN gold_blind b ON b.document_id = p.document_id AND b.field = f.field"
        " LEFT JOIN gold_field g ON g.document_id = p.document_id AND g.field = f.field"
        " ORDER BY p.document_id, f.field"
    ).fetchall()
    if not any(r[2] is not None for r in rows):
        raise UserError(
            "Нет слепой разметки: выберите договоры (docreader eval blind pick) и загрузите "
            "их разметку (docreader eval blind load ФАЙЛ)"
        )
    pairs: list[BlindPair] = []
    shown: dict[tuple[str, str], tuple[str, str, str]] = {}
    for doc, field, b_state, b_norm, b_text, b_load, g_state, g_norm, g_text, g_path, g_load in (
        rows
    ):
        field_spec = catalog.field(field)
        blind_value = current_value(field_spec, b_state, b_text, b_norm) if b_state else None
        reviewed = current_value(field_spec, g_state, g_text, g_norm) if g_state else None
        after = b_load is None or (g_load is not None and g_load > b_load)
        pairs.append(BlindPair(doc, field, blind_value, reviewed,
                               GoldPath(g_path) if g_path else None, after))
        shown[(doc, field)] = (_shown(b_state, b_text), _shown(g_state, g_text), g_path or "")
    totals = blind_totals(pairs)
    cases = []
    csv_rows = []
    for pair in pairs:
        outcome = blind_outcome(catalog.field(pair.field), pair)
        if outcome is None:
            continue
        content = "|".join((
            evaluation.gold_fingerprint(pair.blind), evaluation.gold_fingerprint(pair.reviewed)
        ))
        cases.append(evaluation.CaseRow(
            f"{pair.document_id}/{pair.field}", pair.document_id, outcome.value,
            evaluation.gold_fingerprint(GoldValue(GoldState.VALUE, (content,))),
            field=pair.field,
            flags=(outcomes.CONFIRMED,) if _confirmed(pair, outcome) else (),
        ))
        blind_text, reviewed_text, path = shown[(pair.document_id, pair.field)]
        csv_rows.append([pair.document_id, pair.field, outcome.value, blind_text,
                         reviewed_text, path])
    now = datetime.now()

    def write_file(record: int) -> str:
        path = evaluation.review_path(data_dir, "blind-report", record, now)
        evaluation.write_csv(
            path, ["document_id", "field", "outcome", "blind", "reviewed", "path"], csv_rows
        )
        return relative_label(path, data_dir)

    record = evaluation.write_record(
        conn,
        stage=EvalStage.GOLD_BLIND,
        label=label,
        provenance={"code_version": code_version()},
        gold_sha256=gold.current_sha256(conn),
        questions_sha256=None,
        reviewed_share=evaluation.reviewed_share(conn),
        blind_summary=None,
        metrics=totals.as_dict(),
        cases=cases,
        review_file=write_file,
        from_file=None,
    )
    review_file = conn.execute(
        "SELECT review_file FROM eval_result WHERE id = %s", (record,)
    ).fetchone()[0]  # type: ignore[index]  # row stored just above
    return BlindReport(record, totals, review_file)


def load_file(
    conn: psycopg.Connection, data_dir: Path, path: Path, *, yes: bool
) -> tuple[gold.ParsedGold, gold.LoadReport]:
    """Read a filled blind template (.csv) and load it as the blind control."""
    if path.suffix.lower() != ".csv":
        raise UserError("ожидается заполненный шаблон .csv")
    try:
        data = path.read_bytes()
    except OSError:
        raise UserError(f"файл не читается: {path}") from None
    parsed = parse_blind_file(conn, data)
    loaded = gold.load(
        conn, parsed, file_name=relative_label(path, data_dir), file_bytes=data, yes=yes
    )
    return parsed, loaded
