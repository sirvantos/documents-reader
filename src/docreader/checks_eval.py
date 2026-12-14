"""The rule usefulness report (feature 06, research R-10): `docreader check report`.

Split from `evaluation.py` (feature 15, T067); the record writer and the gold helpers stay there.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import psycopg

from docreader import catalog, checks, db, outcomes
from docreader.config import Settings, relative_label
from docreader.errors import UserError
from docreader.evaluation import (
    ABSENT_WORD,
    GOLD_SEPARATOR,
    CaseRow,
    collect_extraction,
    gold_fingerprint,
    gold_rows,
    latest_blind_summary,
    review_path,
    reviewed_share,
    write_csv,
    write_record,
)
from docreader.fields import EXTRACTED_NAMES
from docreader.gold import GoldState, current_sha256
from docreader.outcomes import EvalStage

_DECISION_FLAGS = frozenset({"human_confirmed", "human_corrected", "human_absent",
                             checks.SYSTEM_CHANGED})
_QUEUE = (checks.FieldStatus.NEEDS_REVIEW.value, checks.FieldStatus.REJECTED.value)


@dataclass(frozen=True)
class CheckReportRecord:
    """The written record of `check report`: counts, ids and rule codes only."""

    record: int
    label: str
    gold_version: str
    metrics: dict[str, Any]
    no_gold: int
    stale: int
    review_file: str


def _decision_free_statuses(
    conn: psycopg.Connection, settings: Settings, doc: str
) -> dict[str, str]:
    """Status of every field of a document as the rules give it, without any decision."""
    stored = {
        field: (status, set(flags))
        for field, status, flags in conn.execute(
            "SELECT field, status, flags FROM field_status WHERE document_id = %s", (doc,)
        )
    }
    if not any(flags & _DECISION_FLAGS for _, flags in stored.values()):
        return {f: status for f, (status, _) in stored.items()}
    loaded = checks.load_document(conn, doc)
    assert loaded is not None  # fresh checks exist only for a document with extraction
    evaluated = checks.evaluate_document(
        loaded[0], settings.checks, document_needs_review=checks.document_needs_review(conn, doc)
    )
    return {f: ev.status.status.value for f, ev in evaluated.items()}


def check_report(conn: psycopg.Connection, settings: Settings, *, label: str) -> CheckReportRecord:
    """Measure the rules against the gold set and write one record of stage `checks`."""
    gold, written = gold_rows(conn)
    if not gold:
        raise UserError(
            "Нет эталона: отчёт о пользе правил считается по нему. "
            "Загрузите его: docreader eval load ФАЙЛ"
        )
    gold_docs = {doc for doc, _ in gold}
    fresh, stale = checks.split_fresh(conn, settings, checks.documents_with_extraction(conn))
    no_gold = sum(d not in gold_docs for d in (*fresh, *stale))
    stale_count = sum(d in gold_docs for d in stale)
    docs = [d for d in fresh if d in gold_docs]
    fields = [catalog.field(name) for name in EXTRACTED_NAMES]
    collected = collect_extraction(conn, docs, [f.name for f in fields])
    fired: dict[tuple[str, str], list[str]] = {}
    for doc, field, rule in conn.execute(
        "SELECT document_id, field, rule FROM field_check WHERE document_id = ANY(%s)"
        " AND outcome = 'violated' ORDER BY rule", (docs,)
    ):
        fired.setdefault((doc, field), []).append(rule)
    check_runs = sorted({r for (r,) in conn.execute(
        "SELECT DISTINCT run_id FROM field_status WHERE document_id = ANY(%s)", (docs,)
    )})
    cases: list[outcomes.CheckCase] = []
    rows_out: list[CaseRow] = []
    csv_rows: list[list[str]] = []
    for doc in docs:
        statuses = _decision_free_statuses(conn, settings, doc)
        for field in fields:
            status = statuses.get(field.name)
            if status is None:  # a document checked before the group rows existed
                continue
            pair = (doc, field.name)
            g = gold.get(pair)
            result = outcomes.field_outcome(
                field, g, collected.values.get(pair), extracted=True
            )
            verdict = outcomes.check_outcome(result.outcome, status in _QUEUE)
            if verdict is None:
                continue
            rules_fired = tuple(sorted(fired.get(pair, ())))
            cases.append(outcomes.CheckCase(doc, field.name, verdict, rules_fired))
            rows_out.append(CaseRow(
                f"{doc}/{field.name}", doc, verdict.value, gold_fingerprint(g),
                field=field.name, flags=rules_fired,
            ))
            assert g is not None  # a pair with a verdict is labelled
            s = collected.shown.get(pair)
            csv_rows.append([
                doc, field.name, verdict.value, GOLD_SEPARATOR.join(rules_fired),
                s.value if s else "",
                ABSENT_WORD if g.state is GoldState.ABSENT else GOLD_SEPARATOR.join(written[pair]),
            ])
    metrics = outcomes.check_metrics(cases)
    gold_version = current_sha256(conn)
    provenance: dict[str, Any] = {
        "checks_version": checks.CHECKS_VERSION,
        "settings": asdict(settings.checks),
        "extraction_runs": [r["id"] for r in collected.provenance["runs"]],
        "check_runs": check_runs,
    }
    now = datetime.now()

    def write_review(record: int) -> str:
        path = review_path(settings.data_dir, "checks", record, now)
        write_csv(
            path, ("document_id", "field", "outcome", "rules", "system", "gold"), csv_rows
        )
        return relative_label(path, settings.data_dir)

    record = write_record(
        conn, stage=EvalStage.CHECKS, label=label, provenance=provenance,
        gold_sha256=gold_version, questions_sha256=None, reviewed_share=reviewed_share(conn),
        blind_summary=latest_blind_summary(conn), metrics=metrics, cases=rows_out,
        review_file=write_review, from_file=None,
    )
    (review_file,) = db.fetch_row(
        conn.execute("SELECT review_file FROM eval_result WHERE id = %s", (record,))
    )
    return CheckReportRecord(
        record, label, gold_version, metrics, no_gold, stale_count, review_file
    )
