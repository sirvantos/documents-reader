"""The extraction stage: `docreader extract` (feature 05; research R-8, R-9, R-10).

Reads the saved text, parse and page flags of each document, asks the language model
(`llm.py`), checks every field with `verify.py` and replaces the document's `field_value`
rows and its stage state in one transaction (`store_document`).

Feature 16 (specs/022-vat-currency-fields, research R-1, R-2, R-8): the group «НДС и валюта»
is a second request with its own prompt (`extraction_vat_prompt`), first over the price
section, then — when it found none of the three fields — once more over the whole shown
text. Its rows are written apart from the prototype's; the stage state reflects both.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any, LiteralString

import psycopg

from docreader import (
    extraction_groups,
    extraction_prompt,
    extraction_text,
    extraction_vat_prompt,
    llm,
    runs,
    stages,
    verify,
)
from docreader.config import ExtractionSettings, Settings
from docreader.fields import (
    EXTRACTED_FIELDS,
    FIELD_NAMES,
    PROTOTYPE_FIELDS,
    VAT_FIELDS,
    VAT_NAMES,
    Result,
    display_order,
)
from docreader.parsing import UNREAD_FLAGS
from docreader.stages import (
    ExtractTotals,
    RunStage,
    Stage,
    StageRun,
    State,
    Stopped,
)
from docreader.stages import (
    SkippedDocument as SkippedDocument,  # re-exported: callers import it from here
)
from docreader.verify import FieldResult


@dataclass(frozen=True)
class ExtractedDocument:
    """One line of the `extract` output (contracts/cli.md); no values, no quotes."""

    document_id: str
    state: str
    reason: str | None
    found: int
    not_found: int
    rejected: int
    not_found_fields: list[str]  # field names in catalog order
    rejected_fields: list[str]
    seconds: float | None  # time of the model requests; None when none was sent


@dataclass
class ExtractRun(StageRun[ExtractedDocument]):
    """Result of one `extract` command (contracts/cli.md «docreader extract»)."""

    model: str | None = None
    prompt_version: str | None = None
    vat_prompt_version: str | None = None  # the group «НДС и валюта» (feature 16)

    @property
    def totals(self) -> ExtractTotals:
        states = [d.state for d in self.documents]
        return {
            "extracted": sum(1 for s in states if s in (State.DONE, State.NEEDS_REVIEW)),
            "needs_review": states.count(State.NEEDS_REVIEW),
            "failed": states.count(State.FAILED),
            "skipped": len(self.skipped),
            "fields_found": sum(d.found for d in self.documents),
            "fields_not_found": sum(d.not_found for d in self.documents),
            "fields_rejected": sum(d.rejected for d in self.documents),
        }

    def _head(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "prompt_version": self.prompt_version,
            "vat_prompt_version": self.vat_prompt_version,
        }


def _error_reason(exc: Exception) -> str:
    # Only the kind of error: an exception message may quote document text, and the
    # output of `extract` may be sent to the agent (Constitution I).
    return f"ошибка извлечения: {type(exc).__name__}"


def _summary(
    doc_id: str,
    results: Sequence[FieldResult],
    state: State,
    reason: str | None,
    seconds: float | None,
) -> ExtractedDocument:
    return ExtractedDocument(
        document_id=doc_id,
        state=state,
        reason=reason,
        found=sum(1 for r in results if r.result == Result.FOUND),
        not_found=sum(1 for r in results if r.result == Result.NOT_FOUND),
        rejected=sum(1 for r in results if r.result == Result.REJECTED),
        not_found_fields=[r.field for r in results if r.result == Result.NOT_FOUND],
        rejected_fields=[r.field for r in results if r.result == Result.REJECTED],
        seconds=seconds,
    )


def _catalog_order(results: Sequence[FieldResult]) -> list[FieldResult]:
    by_name = {r.field: r for r in results}
    return [by_name[name] for name in display_order(list(by_name))]


def _build_index(conn: psycopg.Connection, doc_id: str) -> verify.TextIndex:
    text, sha = conn.execute(
        "SELECT text, text_sha256 FROM document_text WHERE document_id = %s", (doc_id,)
    ).fetchone() or ("", "")
    clause_rows = conn.execute(
        "SELECT key, kind, start, end_ FROM clause WHERE document_id = %s ORDER BY start",
        (doc_id,),
    ).fetchall()
    clauses = [verify.ClauseRange(key, kind, start, end) for key, kind, start, end in clause_rows]
    spans = [
        (start, end, page, line)
        for start, end, page, line in conn.execute(
            "SELECT start, end_, page_number, line_index FROM text_span"
            " WHERE document_id = %s ORDER BY start",
            (doc_id,),
        )
    ]
    tail_start = next((c.start for c in clauses if c.kind == "tail"), None)
    shown = extraction_text.shown_end(text, tail_start)
    return verify.TextIndex(text, shown, clauses, spans, sha)


def _pages(conn: psycopg.Connection, doc_id: str, codes: Sequence[str]) -> list[int]:
    return [
        page
        for (page,) in conn.execute(
            "SELECT DISTINCT page_number FROM page_flag WHERE document_id = %s"
            " AND code = ANY(%s) ORDER BY page_number",
            (doc_id, list(codes)),
        )
    ]


# --- the price section and the group request (feature 16, research R-1, R-2) ---------------

# A section shorter than this is a heading without its text: the whole shown text is read.
MIN_PRICE_SECTION_CHARS = 50
MAX_GROUP_REQUESTS = 2  # the price section, then once over the whole shown text
# the pattern lives in its group; the name stays for the tests of feature 17 (T009)
_PRICE_TITLE = extraction_groups.VAT.section_title
# The reason of the group in the stage state starts with this, so that a later run of the
# group alone replaces its own part and keeps the prototype's (research R-8).
GROUP_REASON = "НДС и валюта"


@dataclass(frozen=True)
class SectionHead:
    """A parse record that bounds sections: its kind, start and title (`clause`, feature 04)."""

    kind: str
    start: int
    title: str | None


def group_section(
    heads: Sequence[SectionHead], shown_end: int, pattern: re.Pattern[str]
) -> tuple[int, int] | None:
    """`[start, end)` of the first section whose title matches `pattern`, cut at the shown part;
    None when there is none or it is shorter than `MIN_PRICE_SECTION_CHARS` (research R-2)."""
    bounds = sorted((h for h in heads if h.kind in ("section", "tail")), key=lambda h: h.start)
    for i, head in enumerate(bounds):
        if head.kind != "section" or not head.title or not pattern.search(head.title):
            continue
        end = bounds[i + 1].start if i + 1 < len(bounds) else shown_end
        end = min(end, shown_end)
        if end - head.start < MIN_PRICE_SECTION_CHARS:
            return None
        return head.start, end
    return None


def price_section(heads: Sequence[SectionHead], shown_end: int) -> tuple[int, int] | None:
    """`group_section` for the price section («НДС и валюта» group)."""
    return group_section(heads, shown_end, extraction_groups.VAT.section_title)


def _section_heads(conn: psycopg.Connection, doc_id: str) -> list[SectionHead]:
    return [
        SectionHead(kind, start, title)
        for kind, start, title in conn.execute(
            "SELECT kind, start, title FROM clause WHERE document_id = %s"
            " AND kind IN ('section', 'tail') ORDER BY start",
            (doc_id,),
        )
    ]


class _GroupStopped(Exception):
    """The model server stopped during the group request."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _too_long(index: verify.TextIndex, cfg: ExtractionSettings) -> str | None:
    if index.shown_end > cfg.max_shown_chars:
        return (
            f"текст слишком длинный: {index.shown_end} знаков при пределе {cfg.max_shown_chars}"
        )
    return None


def _ask_group(
    client: llm.ModelClient,
    cfg: ExtractionSettings,
    index: verify.TextIndex,
    heads: Sequence[SectionHead],
) -> tuple[list[FieldResult], float | None]:
    """The three fields of the group and the time of its requests (at most two)."""
    section = price_section(heads, index.shown_end)
    inputs: list[tuple[int, int]] = [] if section is None else [section]
    too_long = _too_long(index, cfg)
    if too_long is None:
        inputs.append((0, index.shown_end))
    if not inputs:
        return verify.failed_results(too_long or "", VAT_FIELDS), None
    seconds = 0.0
    results: list[FieldResult] = []
    for start, end in inputs[:MAX_GROUP_REQUESTS]:
        messages = extraction_vat_prompt.build_messages(index.text[start:end])
        started = time.monotonic()
        try:
            answer = client.extract(messages, extraction_vat_prompt.VatAnswer)
        except llm.AnswerFormError:
            reason = f"ответ модели не по форме после {cfg.max_retries} повторов"
            return verify.failed_results(reason, VAT_FIELDS), seconds + time.monotonic() - started
        except llm.ModelRequestError as exc:
            failed = verify.failed_results(str(exc), VAT_FIELDS)
            return failed, seconds + time.monotonic() - started
        except llm.ModelUnavailable as exc:
            raise _GroupStopped(str(exc)) from exc
        seconds += time.monotonic() - started
        results = [
            verify.check_field(spec, getattr(answer, spec.name), index) for spec in VAT_FIELDS
        ]
        results[0] = verify.check_rate_conflict(results[0], index)
        if any(r.result is not Result.NOT_FOUND for r in results):
            break
    return results, seconds


_STATE_RANK = {State.DONE: 0, State.NEEDS_REVIEW: 1, State.FAILED: 2}


def _group_part(state: State, reason: str | None) -> tuple[State, str | None]:
    return state, None if reason is None else f"{GROUP_REASON}: {reason}"


def combine_states(
    base: tuple[State, str | None], group: tuple[State, str | None]
) -> tuple[State, str | None]:
    """The worse of two states (`failed` > `needs_review` > `done`), reasons joined by «; »."""
    state = max(State(base[0]), State(group[0]), key=lambda s: _STATE_RANK[s])
    parts = [r for r in (base[1], group[1]) if r]
    return state, "; ".join(parts) or None


def _without_group_part(
    state: str, reason: str | None, prototype_failed: bool
) -> tuple[State, str | None]:
    """The prototype's part of a stored stage state: the group's reason parts dropped."""
    prefix = GROUP_REASON + ":"
    kept = "; ".join(p for p in (reason or "").split("; ") if p and not p.startswith(prefix))
    if prototype_failed:
        return State.FAILED, kept or None
    if not kept:
        return State.DONE, None  # the failure or the review was the group's
    return (State.FAILED if State(state) is State.FAILED else State.NEEDS_REVIEW), kept


def _extract_document(
    conn: psycopg.Connection,
    settings: Settings,
    client: llm.ModelClient,
    run_id: int,
    doc_id: str,
    result: ExtractRun,
    *,
    prototype: bool = True,
) -> None:
    """Extract one document; appends to `result` unless the model server stopped.

    `prototype` False: only the group request (a document whose prototype rows are kept,
    research R-8); its stage state is the worse of the stored prototype part and the group's.
    """
    cfg = settings.extraction
    seconds: float | None = None
    fields = EXTRACTED_FIELDS if prototype else VAT_FIELDS
    try:
        index = _build_index(conn, doc_id)
        low_quality = _pages(conn, doc_id, ["low_recognition_quality"])
        unread = _pages(conn, doc_id, UNREAD_FLAGS)
        party = verify.PartyResult(found=False)
        results: list[FieldResult] = []
        if prototype:
            too_long = _too_long(index, cfg)
            if too_long is not None:
                results = verify.failed_results(too_long)
            else:
                messages = extraction_prompt.build_messages(index.text[: index.shown_end])
                started = time.monotonic()
                try:
                    answer = client.extract(messages, extraction_prompt.ExtractionAnswer)
                except llm.AnswerFormError:
                    seconds = time.monotonic() - started
                    results = verify.failed_results(
                        f"ответ модели не по форме после {cfg.max_retries} повторов"
                    )
                except llm.ModelRequestError as exc:
                    seconds = time.monotonic() - started
                    results = verify.failed_results(str(exc))
                except llm.ModelUnavailable as exc:
                    result.stopped = Stopped(doc_id, str(exc))
                    return
                else:
                    seconds = time.monotonic() - started
                    results = [
                        verify.check_field(spec, getattr(answer, spec.name), index)
                        for spec in PROTOTYPE_FIELDS
                    ]
                    party = verify.check_party(answer.other_party, index)
        try:
            group, group_seconds = _ask_group(client, cfg, index, _section_heads(conn, doc_id))
        except _GroupStopped as stop:
            result.stopped = Stopped(doc_id, stop.reason)
            return
        if group_seconds is not None:
            seconds = (seconds or 0.0) + group_seconds
        group_state = _group_part(*verify.document_state(
            group,
            verify.PartyResult(found=False),
            low_quality_pages=low_quality,
            unread_pages=[],  # the prototype's part names them
            shown_last_page=index.shown_last_page,
            document_id=doc_id,
        ))
        if prototype:
            base = verify.document_state(
                results,
                party,
                low_quality_pages=low_quality,
                unread_pages=unread,
                shown_last_page=index.shown_last_page,
                document_id=doc_id,
            )
            state, reason = combine_states(base, group_state)
            results = [*results, *group]
            store_document(conn, doc_id, results, state, reason, run_id, index.text_sha256)
        else:
            results = group
            state, reason = store_group(
                conn, doc_id, group, group_state, run_id, index.text_sha256
            )
    except Exception as exc:  # one document's failure must not stop the others
        reason = _error_reason(exc)
        results = verify.failed_results(reason, fields)
        state = State.FAILED
        sha = None
        try:
            sha = conn.execute(
                "SELECT text_sha256 FROM document_text WHERE document_id = %s", (doc_id,)
            ).fetchone()
            if sha is not None:
                store_document(conn, doc_id, results, state, reason, run_id, sha[0])
        except Exception as store_exc:  # last resort: record only the stage state
            reason = f"{reason}; запись результатов не удалась: {type(store_exc).__name__}"
            results = verify.failed_results(reason, fields)
            sha = None
        if sha is None:  # no stored text, or the write failed: only the stage state
            with conn.transaction():
                stages.set_state(conn, doc_id, Stage.EXTRACTION, State.FAILED, reason, run_id)
    result.documents.append(_summary(doc_id, _catalog_order(results), state, reason, seconds))


# Documents due for the backfill of the group «НДС и валюта» (feature 16, R-8): the
# prototype rows exist and are not failed, the extraction stage is not waiting for a new
# extraction (pending: the text changed, both requests run), and the group rows are missing
# or failed. Constant SQL for `stages.select_parsed_documents(also_due=...)`; the names are
# those of `PROTOTYPE_FIELDS[0]` and `VAT_NAMES` (tests/unit/test_extraction_vat_section.py).
_GROUP_MISSING: LiteralString = (
    "SELECT v.document_id FROM field_value v"
    " JOIN stage_status s ON s.document_id = v.document_id AND s.stage = 'extraction'"
    " WHERE v.field = 'contract_number' AND v.result <> 'failed' AND s.state <> 'pending'"
    " AND NOT EXISTS (SELECT 1 FROM field_value g WHERE g.document_id = v.document_id"
    "  AND g.field IN ('vat_rate', 'vat_amount', 'currency') AND g.result <> 'failed')"
)


def backfill_due(conn: psycopg.Connection, only: Collection[str] | None = None) -> set[str]:
    """Documents that need only the group request, limited to `only` when given."""
    due = {doc_id for (doc_id,) in conn.execute(_GROUP_MISSING)}
    return due if only is None else due & set(only)


def extract_documents(
    conn: psycopg.Connection,
    settings: Settings,
    seqs: Sequence[int] | None,
    *,
    all_documents: bool = False,
    label: str | None = None,
    only: Collection[str] | None = None,
    on_document: Callable[[str, int, int], None] | None = None,
) -> ExtractRun:
    """Extract the chosen documents (contracts/cli.md «docreader extract»); T017.

    `seqs` → those documents if available (others skipped with a reason);
    `all_documents` → every available document (both requests); neither → available
    documents whose `extraction` stage is `pending` or `failed` or which are due for the
    backfill of the group (`backfill_due`: only the group request, the prototype rows and
    decisions stay), limited to `only` when given (an explicit
    selection with `only` is a ValueError). Nothing to extract → `run_id` None.
    `on_document(id, number, total)` is called before each document is extracted.
    A stopped model server ends the run with `stopped` set; the caller exits with code 2.
    """
    stages.check_selection(seqs, all_documents, only)
    chosen, skipped = stages.select_parsed_documents(
        conn, seqs, all_documents, only, stage=Stage.EXTRACTION, also_due=_GROUP_MISSING
    )
    # an explicit selection asks both requests; the default one backfills the group only
    group_only = set() if seqs or all_documents else backfill_due(conn)
    result = ExtractRun(skipped=skipped)
    if not chosen:
        return result
    client = llm.load_client(settings.extraction)
    served = client.check()
    run_settings = {
        "extraction": settings.settings_for_run()["extraction"],
        "prompt_sha256": extraction_prompt.prompt_sha256(),
        "vat_prompt_version": extraction_vat_prompt.PROMPT_VERSION,
        "vat_prompt_sha256": extraction_vat_prompt.prompt_sha256(),
        "served_model": served,
    }
    run_id = runs.start_run(conn, RunStage.EXTRACTION, run_settings, label)
    runs.set_run_details(
        conn, run_id, model=settings.extraction.model,
        prompt_version=extraction_prompt.PROMPT_VERSION,
    )
    result.run_id = run_id
    result.model = settings.extraction.model
    result.prompt_version = extraction_prompt.PROMPT_VERSION
    result.vat_prompt_version = extraction_vat_prompt.PROMPT_VERSION
    try:
        for number, doc_id in enumerate(chosen, 1):
            if on_document is not None:
                on_document(doc_id, number, len(chosen))
            _extract_document(
                conn, settings, client, run_id, doc_id, result,
                prototype=doc_id not in group_only,
            )
            if result.stopped:
                break
    except KeyboardInterrupt:
        # the current document is not written: its transaction() block rolled back
        result.interrupted = True
    runs.finish_run(conn, run_id)
    return result


_INSERT = (
    "INSERT INTO field_value (document_id, field, result, value_text, value_normalized,"
    " quote, quote_start, quote_end, clause_key, page, pages, reason, proposed_value,"
    " proposed_quote, proposed_clause, source_text_sha256, run_id)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_SETS = (frozenset(FIELD_NAMES), frozenset(VAT_NAMES), frozenset(FIELD_NAMES + VAT_NAMES))


def _rows(
    doc_id: str, results: Sequence[FieldResult], run_id: int, text_sha256: str
) -> tuple[list[str], list[tuple]]:
    """The field names of a complete set and its rows; ValueError before anything is written."""
    counts = Counter(r.field for r in results)
    if len(results) != len(counts) or frozenset(counts) not in _SETS:
        raise ValueError(
            "нужно ровно шесть полей прототипа, три поля группы или все девять,"
            " по одному результату на поле"
        )
    rows = [
        (
            doc_id, r.field, str(r.result), r.value_text, r.value_normalized, r.quote,
            r.quote_start, r.quote_end, r.clause_key, r.page,
            list(r.pages) if r.pages is not None else None, r.reason, r.proposed_value,
            r.proposed_quote, r.proposed_clause, text_sha256, run_id,
        )
        for r in results
    ]
    return list(counts), rows


def _replace_rows(
    conn: psycopg.Connection, doc_id: str, names: list[str], rows: list[tuple]
) -> None:
    conn.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)", (doc_id, names)
    )
    with conn.cursor() as cur:
        cur.executemany(_INSERT, rows)


def store_document(
    conn: psycopg.Connection,
    doc_id: str,
    results: Sequence[FieldResult],
    state: State,
    reason: str | None,
    run_id: int,
    text_sha256: str,
) -> None:
    """Replace the rows of these fields of `doc_id` and set its extraction state, all or nothing.

    `results`: exactly one result per field of the prototype (six), of the group (three) or of
    both (nine), otherwise ValueError before anything is written; only the rows of those
    fields are replaced. A row the schema refuses (a CHECK of 0005 or 0011) rolls the whole
    document back: its previous rows and state stay (data-model.md «Состояние этапа»).
    """
    names, rows = _rows(doc_id, results, run_id, text_sha256)
    with conn.transaction():
        stages.lock(conn, doc_id, Stage.EXTRACTION)
        _replace_rows(conn, doc_id, names, rows)
        stages.set_state(conn, doc_id, Stage.EXTRACTION, state, reason, run_id)


def store_group(
    conn: psycopg.Connection,
    doc_id: str,
    results: Sequence[FieldResult],
    group_state: tuple[State, str | None],
    run_id: int,
    text_sha256: str,
) -> tuple[State, str | None]:
    """Replace the three group rows and set the stage state to the worse of the stored
    prototype part and the group's (research R-8); returns the state set.

    The prototype rows and their decisions stay; a previous reason part of the group is
    replaced, the prototype's parts are kept.
    """
    names, rows = _rows(doc_id, results, run_id, text_sha256)
    if set(names) != set(VAT_NAMES):
        raise ValueError("нужно ровно три поля группы, по одному результату на поле")
    with conn.transaction():
        stages.lock(conn, doc_id, Stage.EXTRACTION)
        stored = conn.execute(
            "SELECT state, reason FROM stage_status WHERE document_id = %s AND stage = %s",
            (doc_id, Stage.EXTRACTION),
        ).fetchone()
        failed = conn.execute(
            "SELECT EXISTS (SELECT 1 FROM field_value WHERE document_id = %s"
            " AND field = ANY(%s) AND result = %s)",
            (doc_id, list(FIELD_NAMES), Result.FAILED),
        ).fetchone()
        state, reason = stored if stored is not None else (State.PENDING, None)
        base = _without_group_part(state, reason, bool(failed and failed[0]))
        new_state, new_reason = combine_states(base, group_state)
        _replace_rows(conn, doc_id, names, rows)
        stages.set_state(conn, doc_id, Stage.EXTRACTION, new_state, new_reason, run_id)
    return new_state, new_reason
