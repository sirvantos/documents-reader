"""Test helper (T001): rows of a document's extraction, its statuses and decisions.

The rows are synthetic. A found value takes a real `text_span` range of the document, so
its quote is `document_text.text[quote_start:quote_end]`, and every row carries the current
text hash. The document must already be added, read and parsed by the test; the clause of
a found value is the clause of the parse that holds its quote. Nothing here reads a real
contract. The connection is autocommit: each function writes in one explicit transaction.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import asdict

import psycopg

from docreader import checks, runs, stages
from docreader.config import Settings
from docreader.fields import FIELD_NAMES, PROTOTYPE_FIELDS, FieldSpec
from docreader.stages import RunStage, Stage, State

VARIANTS: tuple[str, ...] = ("not_found", "rejected")
KINDS: tuple[str, ...] = ("confirm", "correct", "absent")

# field -> (status, reasons, flags) of its field_status row
StatusMap = Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]]

_INSERT_VALUE = (
    "INSERT INTO field_value (document_id, field, result, value_text, value_normalized,"
    " quote, quote_start, quote_end, clause_key, page, pages, reason, proposed_value,"
    " proposed_quote, proposed_clause, source_text_sha256, run_id)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_INSERT_STATUS = (
    "INSERT INTO field_status (document_id, field, status, reasons, flags,"
    " extraction_run_id, checks_version, settings_sha256, run_id)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_INSERT_DECISION = (
    "INSERT INTO field_decision (document_id, field, kind, value_text, value_normalized,"
    " clause_key, system_result, system_normalized, answers_sha256)"
    " VALUES (%s, %s, %s, %s, %s, NULL, %s, %s, %s)"
)


def _document_text(conn: psycopg.Connection, document_id: str) -> tuple[str, str]:
    row = conn.execute(
        "SELECT text, text_sha256 FROM document_text WHERE document_id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"{document_id} has no read text: add and read it first")
    return row[0], row[1]


def _clause_key(conn: psycopg.Connection, document_id: str, position: int) -> str:
    row = conn.execute(
        "SELECT key FROM clause WHERE document_id = %s AND start <= %s AND %s < end_"
        " ORDER BY start DESC LIMIT 1",
        (document_id, position, position),
    ).fetchone()
    if row is None:
        raise ValueError(f"no clause of {document_id} holds position {position}: parse it first")
    return str(row[0])


def insert_extraction(
    conn: psycopg.Connection,
    document_id: str,
    *,
    variants: Mapping[str, str] | None = None,
    fields: Sequence[FieldSpec] = PROTOTYPE_FIELDS,
) -> int:
    """Insert a synthetic extraction run with a field_value row per field; return the run id.

    `fields`: the six prototype fields by default; `EXTRACTED_FIELDS` adds the group «НДС и
    валюта» (feature 16). Every field is `found` unless `variants` maps it to `not_found`
    or `rejected`. Found values take the text spans of the document in order (the i-th
    field takes the i-th span). The stage `extraction` of the document is set to done
    with this run, as the extract command does.
    """
    chosen = dict(variants or {})
    unknown = set(chosen) - {spec.name for spec in fields}
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")
    wrong = {v for v in chosen.values() if v not in VARIANTS}
    if wrong:
        raise ValueError(f"variants must be one of {VARIANTS}, got {sorted(wrong)}")
    text, text_sha = _document_text(conn, document_id)
    spans = conn.execute(
        "SELECT start, end_, page_number FROM text_span WHERE document_id = %s ORDER BY start",
        (document_id,),
    ).fetchall()
    if len(spans) < len(fields):
        raise ValueError(f"{document_id} needs {len(fields)} text spans")

    with conn.transaction():
        run_id = runs.start_run(conn, RunStage.EXTRACTION, {})
        rows: list[tuple] = []
        for index, spec in enumerate(fields):
            variant = chosen.get(spec.name)
            if variant == "not_found":
                row = (
                    document_id, spec.name, "not_found", None, None, None, None, None, None,
                    None, None, None, None, None, None, text_sha, run_id,
                )
            elif variant == "rejected":
                reason = f"тестовое отклонение поля {spec.name}"
                row = (
                    document_id, spec.name, "rejected", None, None, None, None, None, None,
                    None, None, reason, None, None, None, text_sha, run_id,
                )
            else:
                start, end, page = spans[index]
                quote = text[start:end]
                value = quote.strip()[:40]
                row = (
                    document_id, spec.name, "found", value, value, quote, start, end,
                    _clause_key(conn, document_id, start), page, [page],
                    None, None, None, None, text_sha, run_id,
                )
            rows.append(row)
        conn.execute("DELETE FROM field_value WHERE document_id = %s", (document_id,))
        with conn.cursor() as cur:
            cur.executemany(_INSERT_VALUE, rows)
        stages.set_state(conn, document_id, Stage.EXTRACTION, State.DONE, None, run_id)
    return run_id


def insert_statuses(
    conn: psycopg.Connection,
    settings: Settings,
    document_id: str,
    extraction_run_id: int,
    *,
    statuses: StatusMap | None = None,
) -> int:
    """Insert a run of stage `checks` and six field_status rows; return the run id.

    Every field is `accepted` with no reasons and no flags unless `statuses` maps it to
    (status, reasons, flags). The rows carry the current rules version and `[checks]`
    fingerprint, so `checks.stored_status` and `checks.is_stale` see them as fresh.
    """
    chosen = dict(statuses or {})
    unknown = set(chosen) - set(FIELD_NAMES)
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")
    fingerprint = checks.settings_fingerprint(settings.checks)
    run_settings = {"checks": asdict(settings.checks), "checks_version": checks.CHECKS_VERSION}
    with conn.transaction():
        run_id = runs.start_run(conn, RunStage.CHECKS, run_settings)
        rows = []
        for name in FIELD_NAMES:
            status, reasons, flags = chosen.get(name, ("accepted", (), ()))
            rows.append((
                document_id, name, status, list(reasons), list(flags),
                extraction_run_id, checks.CHECKS_VERSION, fingerprint, run_id,
            ))
        with conn.cursor() as cur:
            cur.executemany(_INSERT_STATUS, rows)
    return run_id


def insert_decision(
    conn: psycopg.Connection,
    document_id: str,
    field: str,
    kind: str,
    *,
    value_text: str | None = None,
    system_result: str = "found",
    system_normalized: str | None = None,
) -> None:
    """Insert the analyst's decision on one field (`confirm`, `correct` or `absent`).

    A `correct` decision carries `value_text` (also stored as the normalized value); the
    other kinds carry none. `answers_sha256` is a fixed synthetic hash of the decision.
    """
    if field not in FIELD_NAMES:
        raise ValueError(f"unknown field: {field}")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind}")
    if (kind == "correct") != (value_text is not None):
        raise ValueError("a correction carries its value, the other decisions carry none")
    answers_sha = hashlib.sha256(f"{document_id}/{field}/{kind}".encode()).hexdigest()
    with conn.transaction():
        conn.execute(
            _INSERT_DECISION,
            (
                document_id, field, kind, value_text, value_text,
                system_result, system_normalized, answers_sha,
            ),
        )
