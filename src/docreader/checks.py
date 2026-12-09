"""Rule checks and field statuses of the six prototype fields (feature 06).

The schema of migration 0008 and its enums; the rules, statuses and commands come in the
tasks that follow (specs/010-rule-checks/research.md).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from dataclasses import field as dataclass_field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import NamedTuple, TypedDict

import psycopg

from docreader import catalog, numwords, runs, stages, textnorm, values
from docreader.config import CheckSettings, Settings
from docreader.errors import UserError
from docreader.ids import parse_document_id
from docreader.stages import RunStage, Stage, State

# Changes with any change of a rule or of the status table (research R-2).
CHECKS_VERSION = "06.1"


class RuleOutcome(StrEnum):
    """The outcome of one rule on one field."""

    PASSED = "passed"
    VIOLATED = "violated"
    NOT_APPLIED = "not_applied"


class FieldStatus(StrEnum):
    """The status of a field (research R-6)."""

    ACCEPTED = "accepted"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"
    NOT_FOUND = "not_found"


class DecisionKind(StrEnum):
    """The analyst's decision on a queue card (research R-9)."""

    CONFIRM = "confirm"
    CORRECT = "correct"
    ABSENT = "absent"


@dataclass(frozen=True)
class FieldRow:
    """One extracted field of a contract as the rules see it."""

    result: str  # found / not_found / rejected / failed
    value_text: str | None
    value_normalized: str | None
    quote: str | None
    after: str  # the text right after the value


@dataclass(frozen=True)
class DocFields:
    """The six prototype fields of a contract (by field name) and its clean text."""

    rows: dict[str, FieldRow]
    text: str


@dataclass(frozen=True)
class RuleCheck:
    """The outcome of a rule on one field and its reason (None when passed)."""

    outcome: RuleOutcome
    reason: str | None


@dataclass(frozen=True)
class Rule:
    """A rule: its code, the fields it covers and the function that runs it."""

    code: str
    fields: tuple[str, ...]
    fn: Callable[[DocFields, CheckSettings], dict[str, RuleCheck]]


_PASSED = RuleCheck(RuleOutcome.PASSED, None)
_AMOUNTS = ("amount_without_vat", "amount_with_vat")
_PARTIES = ("customer_name_short", "contractor_name_short")
_REQUIRED = (
    "contract_number", "customer_name_short", "contractor_name_short",
    "amount_without_vat", "amount_with_vat",
)
_ALL = (*_REQUIRED, "contract_end_date")


def _present(row: FieldRow) -> str | None:
    """The normalized value of a found field, None when there is no value to check."""
    if row.result == "found" and row.value_normalized is not None:
        return row.value_normalized
    return None


def _no_value() -> RuleCheck:
    return RuleCheck(RuleOutcome.NOT_APPLIED, "no_value")


def _required(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    return {
        name: RuleCheck(RuleOutcome.VIOLATED, "required_missing")
        if doc.rows[name].result == "not_found" else _PASSED
        for name in _REQUIRED
    }


def _kind_valid(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    out: dict[str, RuleCheck] = {}
    for name in _ALL:
        value = _present(doc.rows[name])
        if value is None:
            out[name] = _no_value()
            continue
        try:
            values.normalize_field(catalog.field(name), value)
        except ValueError:
            out[name] = RuleCheck(RuleOutcome.VIOLATED, "kind_invalid")
        else:
            out[name] = _PASSED
    return out


def _amount_positive(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    out: dict[str, RuleCheck] = {}
    for name in _AMOUNTS:
        value = _present(doc.rows[name])
        if value is None:
            out[name] = _no_value()
        elif Decimal(value) <= 0:
            out[name] = RuleCheck(RuleOutcome.VIOLATED, "not_positive")
        else:
            out[name] = _PASSED
    return out


def _amount_words(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    """The words in brackets with the amount spell its roubles (research R-3)."""
    out: dict[str, RuleCheck] = {}
    for name in _AMOUNTS:
        row = doc.rows[name]
        value = _present(row)
        if value is None:
            out[name] = _no_value()
            continue
        words = numwords.words_of_amount(row.value_text or "", row.after)
        if words is None:
            out[name] = RuleCheck(RuleOutcome.NOT_APPLIED, "no_words")
            continue
        number = numwords.words_to_int(words)
        if number is None:
            out[name] = RuleCheck(RuleOutcome.VIOLATED, "words_unreadable")
        elif number != int(Decimal(value)):
            out[name] = RuleCheck(RuleOutcome.VIOLATED, "words_differ")
        else:
            out[name] = _PASSED
    return out


_RATE = re.compile(r"НДС\W{0,3}(\d{1,2}(?:[.,]\d+)?)\s*%", re.IGNORECASE)
_EXEMPT = re.compile(r"не\s+облага", re.IGNORECASE)
_KOPECK = Decimal("0.01")


def _vat_consistent(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    """With VAT = without VAT × (1 + rate), rounded half up to the kopeck (research R-4).

    The rate is the first one written in the quotes of the two amounts, else
    `[checks] vat_rate`; «не облагается» in the text wins over a missing amount.
    """
    if _EXEMPT.search(doc.text):
        return dict.fromkeys(_AMOUNTS, RuleCheck(RuleOutcome.NOT_APPLIED, "exempt"))
    without, with_vat = (_present(doc.rows[name]) for name in _AMOUNTS)
    if without is None or with_vat is None:
        return dict.fromkeys(_AMOUNTS, RuleCheck(RuleOutcome.NOT_APPLIED, "one_amount"))
    quotes = " ".join(doc.rows[name].quote or "" for name in _AMOUNTS)
    m = _RATE.search(quotes)
    rate = Decimal(m.group(1).replace(",", ".")) if m else Decimal(str(settings.vat_rate))
    expected = (Decimal(without) * (1 + rate / 100)).quantize(_KOPECK, rounding=ROUND_HALF_UP)
    if expected != Decimal(with_vat):
        return dict.fromkeys(_AMOUNTS, RuleCheck(RuleOutcome.VIOLATED, "vat_mismatch"))
    return dict.fromkeys(_AMOUNTS, _PASSED)


def _parties_differ(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    a, b = (_present(doc.rows[name]) for name in _PARTIES)
    if a is None or b is None:
        return dict.fromkeys(_PARTIES, RuleCheck(RuleOutcome.NOT_APPLIED, "one_party"))
    if values.same_value(catalog.field("customer_name_short"), a, b):
        return dict.fromkeys(_PARTIES, RuleCheck(RuleOutcome.VIOLATED, "same_parties"))
    return dict.fromkeys(_PARTIES, _PASSED)


def _end_date_range(doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    value = _present(doc.rows["contract_end_date"])
    if value is None:
        return {"contract_end_date": _no_value()}
    low = date.fromisoformat(settings.end_date_min)
    high = date.fromisoformat(settings.end_date_max)
    if not low <= date.fromisoformat(value) <= high:
        return {"contract_end_date": RuleCheck(RuleOutcome.VIOLATED, "date_out_of_range")}
    return {"contract_end_date": _PASSED}


RULES: tuple[Rule, ...] = (
    Rule("required", _REQUIRED, _required),
    Rule("kind_valid", _ALL, _kind_valid),
    Rule("amount_positive", _AMOUNTS, _amount_positive),
    Rule("amount_words", _AMOUNTS, _amount_words),
    Rule("vat_consistent", _AMOUNTS, _vat_consistent),
    Rule("parties_differ", _PARTIES, _parties_differ),
    Rule("end_date_range", ("contract_end_date",), _end_date_range),
)


def apply(code: str, doc: DocFields, settings: CheckSettings) -> dict[str, RuleCheck]:
    """Run the rule `code` on a contract; KeyError for an unknown code."""
    for rule in RULES:
        if rule.code == code:
            return rule.fn(doc, settings)
    raise KeyError(code)


# --- the status of a field (research R-6) -------------------------------------------------

FIELDS = _ALL
DOCUMENT_NEEDS_REVIEW = "document_needs_review"
HUMAN_FLAGS = {
    DecisionKind.CONFIRM: "human_confirmed",
    DecisionKind.CORRECT: "human_corrected",
    DecisionKind.ABSENT: "human_absent",
}
SYSTEM_CHANGED_FLAG = "system_changed"


@dataclass(frozen=True)
class StoredDecision:
    """An analyst's decision and the system value it was taken on (research R-6, R-9)."""

    kind: DecisionKind
    value_normalized: str | None
    system_result: str
    system_normalized: str | None
SYSTEM_CHANGED = "system_changed"


@dataclass(frozen=True)
class Status:
    """A field's status, its reasons (`rule:code` or `extraction:result`) and flags."""

    status: FieldStatus
    reasons: tuple[str, ...]
    flags: tuple[str, ...]


@dataclass(frozen=True)
class FieldEvaluation:
    status: Status
    checks: dict[str, RuleCheck]


def _rules_of(field: str) -> tuple[Rule, ...]:
    return tuple(r for r in RULES if field in r.fields)


def evaluate_document(
    doc: DocFields,
    settings: CheckSettings,
    *,
    document_needs_review: bool = False,
    decisions: Mapping[str, StoredDecision] | None = None,
) -> dict[str, FieldEvaluation]:
    """Every rule on every field and the status of each field (research R-6).

    A rejected or failed field is not checked: its rules are `not_applied` with that
    result as the reason (FR-002) and its status follows the extraction (FR-004). A
    decision of the analyst wins while the system value it was taken on is unchanged
    (row 1); once that value changed, the field goes back to the queue (row 2, FR-009).
    The rules are run and stored either way.
    """
    base = _evaluate_without_decisions(doc, settings, document_needs_review)
    for field, decision in (decisions or {}).items():
        row = doc.rows[field]
        ev = base[field]
        same = (row.result, row.value_normalized) == (
            decision.system_result, decision.system_normalized
        )
        if same:
            status = (FieldStatus.NOT_FOUND if decision.kind is DecisionKind.ABSENT
                      else FieldStatus.ACCEPTED)
            new = Status(status, (), (*ev.status.flags, HUMAN_FLAGS[decision.kind]))
        else:
            new = Status(FieldStatus.NEEDS_REVIEW, ev.status.reasons,
                         (*ev.status.flags, SYSTEM_CHANGED_FLAG))
        base[field] = FieldEvaluation(new, ev.checks)
    return base


def _evaluate_without_decisions(
    doc: DocFields, settings: CheckSettings, document_needs_review: bool
) -> dict[str, FieldEvaluation]:
    """Rows 3–7 of research R-6."""
    outcomes: dict[str, dict[str, RuleCheck]] = {f: {} for f in FIELDS}
    for rule in RULES:
        for field, check in rule.fn(doc, settings).items():
            outcomes[field][rule.code] = check
    flags = (DOCUMENT_NEEDS_REVIEW,) if document_needs_review else ()
    out: dict[str, FieldEvaluation] = {}
    for field in FIELDS:
        result = doc.rows[field].result
        if result in ("rejected", "failed"):
            checks = {r.code: RuleCheck(RuleOutcome.NOT_APPLIED, result) for r in _rules_of(field)}
            status = FieldStatus.REJECTED if result == "rejected" else FieldStatus.NEEDS_REVIEW
            out[field] = FieldEvaluation(Status(status, (f"extraction:{result}",), flags), checks)
            continue
        checks = outcomes[field]
        violated = tuple(
            f"{code}:{c.reason}" for code, c in checks.items()
            if c.outcome is RuleOutcome.VIOLATED
        )
        if violated:
            status = FieldStatus.NEEDS_REVIEW
        elif result == "not_found":
            status = FieldStatus.NOT_FOUND
        else:
            status = FieldStatus.ACCEPTED
        out[field] = FieldEvaluation(Status(status, violated, flags), checks)
    return out


# --- staleness (research R-7) --------------------------------------------------------------


@dataclass(frozen=True)
class StoredStatus:
    """What a stored status was computed from."""

    extraction_run_id: int
    checks_version: str
    settings_sha256: str


def settings_fingerprint(settings: CheckSettings) -> str:
    """SHA-256 of the canonical JSON of `[checks]`: a change of a setting makes checks stale."""
    data = json.dumps(asdict(settings), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def is_stale(
    stored: StoredStatus | None, *, extraction_run_id: int, settings: CheckSettings
) -> bool:
    """No checks yet, or computed from another extraction, rules version or settings."""
    return stored is None or (
        stored.extraction_run_id != extraction_run_id
        or stored.checks_version != CHECKS_VERSION
        or stored.settings_sha256 != settings_fingerprint(settings)
    )


# --- the command: load, check, store (research R-1, R-7, R-12) ------------------------------

AFTER_CHARS = 320
SKIP_NO_EXTRACTION = "no_extraction"


def _after(text: str, row: tuple) -> str:
    """Up to `AFTER_CHARS` of the clean text right after the value, inside its quote's reach."""
    value_text, quote_start, quote_end = row
    if not value_text or quote_start is None or quote_end is None:
        return ""
    spans = textnorm.locate(text[quote_start:quote_end], value_text)
    if not spans:
        return ""
    end = quote_start + spans[0][1]
    return text[end : end + AFTER_CHARS]


class StoredFieldRow(NamedTuple):
    """One `field_value` row of a document, in the column order of `load_document`."""

    field: str
    result: str
    value_text: str | None
    value_normalized: str | None
    quote: str | None
    quote_start: int | None
    quote_end: int | None
    run_id: int


def load_document(conn: psycopg.Connection, doc_id: str) -> tuple[DocFields, int] | None:
    """The stored fields of a document and the id of the extraction run; None without them."""
    rows = conn.execute(
        "SELECT field, result, value_text, value_normalized, quote, quote_start, quote_end,"
        " run_id FROM field_value WHERE document_id = %s",
        (doc_id,),
    ).fetchall()
    if not rows:
        return None
    text_row = conn.execute(
        "SELECT text FROM document_text WHERE document_id = %s", (doc_id,)
    ).fetchone()
    text = ""
    if text_row is not None:
        (text,) = text_row
    stored = [StoredFieldRow(*r) for r in rows]
    fields = {
        r.field: FieldRow(
            r.result, r.value_text, r.value_normalized, r.quote,
            _after(text, (r.value_text, r.quote_start, r.quote_end)),
        )
        for r in stored
    }
    return DocFields(fields, text), max(r.run_id for r in stored)


def document_needs_review(conn: psycopg.Connection, doc_id: str) -> bool:
    """Reading or structure of the document is marked `needs_review`."""
    row = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM stage_status WHERE document_id = %s"
        " AND stage = ANY(%s) AND state = %s)",
        (doc_id, [Stage.READING, Stage.STRUCTURE], State.NEEDS_REVIEW),
    ).fetchone()
    if row is None:
        return False
    (needs_review,) = row
    return bool(needs_review)


def stored_status(conn: psycopg.Connection, doc_id: str) -> StoredStatus | None:
    """What the stored statuses were computed from; None when incomplete or inconsistent."""
    rows = conn.execute(
        "SELECT extraction_run_id, checks_version, settings_sha256, count(*)"
        " FROM field_status WHERE document_id = %s"
        " GROUP BY extraction_run_id, checks_version, settings_sha256",
        (doc_id,),
    ).fetchall()
    if len(rows) != 1:
        return None
    (only,) = rows
    run_id, checks_version, settings_sha, field_count = only
    if field_count != len(FIELDS):
        return None
    return StoredStatus(run_id, checks_version, settings_sha)


@dataclass(frozen=True)
class CheckedDocument:
    document_id: str
    counts: dict[str, int]  # status -> number of fields, all four statuses present
    violated: list[str]  # sorted distinct rule codes violated in the document


@dataclass(frozen=True)
class SkippedCheck:
    document_id: str
    reason: str


class CheckTotals(TypedDict):
    checked: int
    skipped: int
    fields: dict[str, int]


class CheckEntryJson(TypedDict):
    document_id: str
    state: str
    reason: str | None
    counts: dict[str, int]
    violated: list[str]


class CheckReportJson(TypedDict):
    run_id: int | None
    checks_version: str
    documents: list[CheckEntryJson]
    totals: CheckTotals


class CheckSummaryJson(TypedDict):
    checks_version: str
    documents: int
    stale: int
    fields: dict[str, dict[str, int]]
    total: dict[str, int]
    decisions: dict[str, int]
    system_changed: int


@dataclass
class CheckReport:
    """Result of one `check` command (contracts/cli.md «docreader check»)."""

    run_id: int | None = None
    documents: list[CheckedDocument] = dataclass_field(default_factory=list)
    skipped: list[SkippedCheck] = dataclass_field(default_factory=list)

    @property
    def totals(self) -> CheckTotals:
        fields = {s.value: 0 for s in FieldStatus}
        for doc in self.documents:
            for status, n in doc.counts.items():
                fields[status] += n
        return {"checked": len(self.documents), "skipped": len(self.skipped), "fields": fields}

    def to_json(self) -> CheckReportJson:
        entries: list[CheckEntryJson] = [
            {"document_id": d.document_id, "state": "checked", "reason": None,
             "counts": d.counts, "violated": d.violated}
            for d in self.documents
        ]
        entries += [
            {"document_id": s.document_id, "state": "skipped", "reason": s.reason,
             "counts": {}, "violated": []}
            for s in self.skipped
        ]
        entries.sort(key=lambda e: e["document_id"])
        return {
            "run_id": self.run_id,
            "checks_version": CHECKS_VERSION,
            "documents": entries,
            "totals": self.totals,
        }


def _candidates(
    conn: psycopg.Connection,
    settings: Settings,
    ids: Sequence[str] | None,
    *,
    all_: bool,
    again: bool,
    only: Collection[str] | None = None,
) -> tuple[list[str], list[SkippedCheck]]:
    """Documents to check, in order, and the named ones that have no extraction."""
    with_values = {
        doc_id: run_id
        for doc_id, run_id in conn.execute(
            "SELECT document_id, max(run_id) FROM field_value GROUP BY document_id"
        )
    }
    if ids:
        chosen: list[str] = []
        skipped: list[SkippedCheck] = []
        for doc_id in dict.fromkeys(ids):
            if not conn.execute("SELECT 1 FROM document WHERE id = %s", (doc_id,)).fetchone():
                raise UserError(f"Документ {doc_id} не найден — список документов: docreader list")
            if doc_id in with_values:
                chosen.append(doc_id)
            else:
                skipped.append(SkippedCheck(doc_id, SKIP_NO_EXTRACTION))
        return chosen, skipped
    ordered = sorted(with_values, key=parse_document_id)
    if all_ or again:
        return ordered, []
    due = [
        doc_id
        for doc_id in stages.narrow_to(ordered, only)
        if is_stale(
            stored_status(conn, doc_id),
            extraction_run_id=with_values[doc_id],
            settings=settings.checks,
        )
    ]
    return due, []


def _store(
    conn: psycopg.Connection,
    settings: Settings,
    run_id: int,
    doc_id: str,
    extraction_run_id: int,
    evaluation: dict[str, FieldEvaluation],
) -> None:
    """Replace the checks, statuses and stage state of one document, all or nothing."""
    fingerprint = settings_fingerprint(settings.checks)
    check_rows = [
        (doc_id, name, code, check.outcome, check.reason, run_id)
        for name, ev in evaluation.items()
        for code, check in ev.checks.items()
    ]
    status_rows = [
        (doc_id, name, ev.status.status, list(ev.status.reasons), list(ev.status.flags),
         extraction_run_id, CHECKS_VERSION, fingerprint, run_id)
        for name, ev in evaluation.items()
    ]
    flagged = sum(
        1 for ev in evaluation.values()
        if ev.status.status in (FieldStatus.NEEDS_REVIEW, FieldStatus.REJECTED)
    )
    with conn.transaction():
        stages.lock(conn, doc_id, Stage.CHECKS)
        conn.execute("DELETE FROM field_check WHERE document_id = %s", (doc_id,))
        conn.execute("DELETE FROM field_status WHERE document_id = %s", (doc_id,))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO field_check (document_id, field, rule, outcome, reason, run_id)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                check_rows,
            )
            cur.executemany(
                "INSERT INTO field_status (document_id, field, status, reasons, flags,"
                " extraction_run_id, checks_version, settings_sha256, run_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                status_rows,
            )
        if flagged:
            stages.set_state(
                conn, doc_id, Stage.CHECKS, State.NEEDS_REVIEW,
                f"полей требует просмотра: {flagged}", run_id,
            )
        else:
            stages.set_state(conn, doc_id, Stage.CHECKS, State.DONE, None, run_id)


def run_checks(
    conn: psycopg.Connection,
    settings: Settings,
    ids: Sequence[str] | None,
    *,
    all_: bool,
    again: bool,
    label: str | None = None,
    only: Collection[str] | None = None,
    on_document: Callable[[str, int, int], None] | None = None,
) -> CheckReport:
    """Check the chosen documents (contracts/cli.md «docreader check»).

    `only` narrows the default selection (not `ids`, `all_`, `again`: a ValueError).
    `on_document(id, number, total)` is called before each document is checked.
    """
    stages.reject_only_with_explicit(only, ids=ids, all_=all_, again=again)
    if all_ and ids:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    chosen, skipped = _candidates(conn, settings, ids, all_=all_, again=again, only=only)
    report = CheckReport(skipped=skipped)
    if not chosen:
        return report
    run_settings = {"checks": asdict(settings.checks), "checks_version": CHECKS_VERSION}
    run_id = runs.start_run(conn, RunStage.CHECKS, run_settings, label)
    report.run_id = run_id
    try:
        for number, doc_id in enumerate(chosen, 1):
            if on_document is not None:
                on_document(doc_id, number, len(chosen))
            # the lock before reading: a decision stored meanwhile (12e, analyze U1) is read
            with conn.transaction():
                stages.lock(conn, doc_id, Stage.CHECKS)
                loaded = load_document(conn, doc_id)
                if loaded is None:  # the extraction vanished since the selection
                    report.skipped.append(SkippedCheck(doc_id, SKIP_NO_EXTRACTION))
                    continue
                doc, extraction_run_id = loaded
                evaluation = evaluate_document(
                    doc, settings.checks,
                    document_needs_review=document_needs_review(conn, doc_id),
                    decisions=load_decisions(conn, doc_id),
                )
                _store(conn, settings, run_id, doc_id, extraction_run_id, evaluation)
            counts = Counter(ev.status.status.value for ev in evaluation.values())
            report.documents.append(CheckedDocument(
                doc_id,
                {s.value: counts.get(s.value, 0) for s in FieldStatus},
                sorted({
                    code for ev in evaluation.values()
                    for code, c in ev.checks.items() if c.outcome is RuleOutcome.VIOLATED
                }),
            ))
    finally:
        runs.finish_run(conn, run_id)
    return report


# --- the summary (research R-7, R-10) ------------------------------------------------------


def _runs_and_text_state(
    conn: psycopg.Connection, doc_ids: Sequence[str]
) -> dict[str, tuple[int, bool]]:
    """Per document with values: (latest run, any value on a text older than the current one)."""
    rows = conn.execute(
        "SELECT v.document_id, max(v.run_id),"
        " bool_or(t.text_sha256 IS NULL OR v.source_text_sha256 <> t.text_sha256)"
        " FROM field_value v LEFT JOIN document_text t ON t.document_id = v.document_id"
        " WHERE v.document_id = ANY(%s) GROUP BY v.document_id",
        (list(doc_ids),),
    ).fetchall()
    return {doc: (run, bool(old)) for doc, run, old in rows}


def extraction_runs(conn: psycopg.Connection, doc_ids: Sequence[str]) -> dict[str, int]:
    """Latest extraction run of each document that has values, in one query (12d, R-11)."""
    return {doc: run for doc, (run, _) in _runs_and_text_state(conn, doc_ids).items()}


def split_fresh(
    conn: psycopg.Connection, settings: Settings, doc_ids: Sequence[str]
) -> tuple[list[str], list[str]]:
    """Documents with extraction split into (checks up to date, checks stale).

    The text is not read. Values extracted from a text that has changed since count as stale.
    """
    state = _runs_and_text_state(conn, doc_ids)
    fresh: list[str] = []
    stale: list[str] = []
    for doc in doc_ids:
        if doc not in state:
            continue
        run_id, on_older_text = state[doc]
        if on_older_text or is_stale(
            stored_status(conn, doc), extraction_run_id=run_id, settings=settings.checks
        ):
            stale.append(doc)
        else:
            fresh.append(doc)
    return fresh, stale


def documents_with_extraction(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT document_id FROM field_value ORDER BY document_id")]


@dataclass(frozen=True)
class CheckSummary:
    """Counts only (no values): statuses per field and in total, decisions, stale documents."""

    documents: int
    stale: int
    fields: dict[str, dict[str, int]]
    total: dict[str, int]
    decisions: dict[str, int]
    system_changed: int

    def to_json(self) -> CheckSummaryJson:
        return {
            "checks_version": CHECKS_VERSION,
            "documents": self.documents,
            "stale": self.stale,
            "fields": self.fields,
            "total": self.total,
            "decisions": self.decisions,
            "system_changed": self.system_changed,
        }


def summarize(conn: psycopg.Connection, settings: Settings) -> CheckSummary:
    """Statuses of the fields of documents with up-to-date checks; stale ones are only counted."""
    docs = documents_with_extraction(conn)
    fresh, stale = split_fresh(conn, settings, docs)
    statuses = [s.value for s in FieldStatus]
    fields = {f: dict.fromkeys(statuses, 0) for f in FIELDS}
    changed = 0
    for field, status, flags in conn.execute(
        "SELECT field, status, flags FROM field_status WHERE document_id = ANY(%s)", (fresh,)
    ):
        fields[field][status] += 1
        changed += SYSTEM_CHANGED in flags
    total = {s: sum(f[s] for f in fields.values()) for s in statuses}
    decisions = dict.fromkeys((k.value for k in DecisionKind), 0)
    for kind, n in conn.execute("SELECT kind, count(*) FROM field_decision GROUP BY kind"):
        decisions[kind] = n
    return CheckSummary(len(docs), len(stale), fields, total, decisions, changed)


# --- decisions (research R-6 rows 1–2, R-8) ------------------------------------------------


def load_decisions(conn: psycopg.Connection, doc_id: str) -> dict[str, StoredDecision]:
    rows = conn.execute(
        "SELECT field, kind, value_normalized, system_result, system_normalized"
        " FROM field_decision WHERE document_id = %s",
        (doc_id,),
    ).fetchall()
    return {f: StoredDecision(DecisionKind(k), v, r, n) for f, k, v, r, n in rows}


def recheck(conn: psycopg.Connection, settings: Settings, doc_ids: Sequence[str]) -> int:
    """Recompute and store the checks of these documents (after decisions); fields counted."""
    report = run_checks(conn, settings, list(doc_ids), all_=False, again=True) if doc_ids else None
    return 0 if report is None else sum(sum(d.counts.values()) for d in report.documents)


def effective_value(conn: psycopg.Connection, doc_id: str, field: str) -> str | None:
    """The value later features use (research R-8): the analyst's while their decision holds,
    else the system value of an accepted field, else none."""
    row = conn.execute(
        "SELECT s.status, s.flags, v.result, v.value_normalized, d.value_normalized"
        " FROM field_status s JOIN field_value v USING (document_id, field)"
        " LEFT JOIN field_decision d USING (document_id, field)"
        " WHERE s.document_id = %s AND s.field = %s",
        (doc_id, field),
    ).fetchone()
    if row is None:
        return None
    status, flags, result, system, decided = row
    state, value = effective_cell(
        FieldStatus(status), flags, str(result),
        None if system is None else str(system), None if decided is None else str(decided),
    )
    return value if state is CellState.EFFECTIVE else None


class CellState(StrEnum):
    """The state of one table cell for later features (feature 10, research R-5).

    The last two are set by the table loader for a whole document, never by
    `effective_cell`.
    """

    EFFECTIVE = "effective"
    UNREVIEWED = "unreviewed"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"
    NOT_FOUND = "not_found"
    NO_EXTRACTION = "no_extraction"
    CHECKS_STALE = "checks_stale"


def effective_cell(
    status: FieldStatus,
    flags: Sequence[str],
    system_result: str,
    system_normalized: str | None,
    decided: str | None,
) -> tuple[CellState, str | None]:
    """The state and the value of a field from its stored status (feature 10, research R-5).

    A decision of the analyst is already reflected in the status and its flags
    (`evaluate_document`): a correction that holds wins with the analyst's value,
    «в договоре нет» is not found. A field that needs review keeps its found system value
    as `unreviewed` (counted only on request); without a value it is `needs_review`.
    A rejected value is never used (principle III).
    """
    if HUMAN_FLAGS[DecisionKind.CORRECT] in flags:
        return CellState.EFFECTIVE, decided
    if HUMAN_FLAGS[DecisionKind.ABSENT] in flags:
        return CellState.NOT_FOUND, None
    has_value = system_result == "found" and system_normalized is not None
    if status is FieldStatus.ACCEPTED:
        if has_value:
            return CellState.EFFECTIVE, system_normalized
        return CellState.NEEDS_REVIEW, None
    if status is FieldStatus.NEEDS_REVIEW:
        if has_value:
            return CellState.UNREVIEWED, system_normalized
        return CellState.NEEDS_REVIEW, None
    if status is FieldStatus.REJECTED:
        return CellState.REJECTED, None
    return CellState.NOT_FOUND, None
