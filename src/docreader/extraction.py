"""The extraction stage: `docreader extract` (feature 05; research R-8, R-9, R-10).

Reads the saved text, parse and page flags of each document, asks the language model
(`llm.py`), checks every field with `verify.py` and replaces the document's `field_value`
rows and its stage state in one transaction (`store_document`).

Feature 16 (specs/022-vat-currency-fields, research R-1, R-2, R-8): the group «НДС и валюта»
is a second request with its own prompt (`extraction_vat_prompt`), first over the price
section, then — when it found none of the three fields — once more over the whole shown
text. Its rows are written apart from the prototype's; the stage state reflects both.

Feature 17 (specs/023-payment-terms-fields, research R-1): the groups are listed in
`extraction_groups.GROUPS` («НДС и валюта», «Оплата»); `store_groups` writes the prototype
and/or whole groups, and the stage state is the worst of its parts (`stage_state`).
"""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import InitVar, dataclass, field
from typing import Any, LiteralString

import psycopg

from docreader import (
    extraction_groups,
    extraction_prompt,
    extraction_text,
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
    # prompt version of each group by its key in `GROUPS` (feature 16: «vat»; feature 17: «payment»)
    group_prompt_versions: dict[str, str] = field(default_factory=dict)
    vat_prompt_version: InitVar[str | None] = None  # the same as group_prompt_versions["vat"]

    def __post_init__(self, vat_prompt_version: str | None) -> None:
        if vat_prompt_version is not None:
            self.group_prompt_versions["vat"] = vat_prompt_version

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
        head: dict[str, Any] = {"model": self.model, "prompt_version": self.prompt_version}
        for group in extraction_groups.GROUPS:
            head[f"{group.key}_prompt_version"] = self.group_prompt_versions.get(group.key)
        return head


# The start of the reason of a document that failed with an exception; its part of the stage
# state stays `failed` even when only the stage state could be written (`stage_state`).
_ERROR_PREFIX = "ошибка извлечения: "


def _error_reason(exc: Exception) -> str:
    # Only the kind of error: an exception message may quote document text, and the
    # output of `extract` may be sent to the agent (Constitution I).
    return f"{_ERROR_PREFIX}{type(exc).__name__}"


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


@dataclass(frozen=True)
class SectionHead:
    """A parse record that bounds sections: its kind, start and title (`clause`, feature 04)."""

    kind: str
    start: int
    title: str | None


def group_sections(
    heads: Sequence[SectionHead],
    shown_end: int,
    pattern: re.Pattern[str],
    limit: int | None,
) -> list[tuple[int, int]]:
    """`[start, end)` of the sections whose title matches `pattern`, in text order, cut at the
    shown part (research R-2). Only the first `limit` matches by heading are taken (None = all);
    those shorter than `MIN_PRICE_SECTION_CHARS` are dropped after that count, so a short match
    uses up its place. Empty when there is none."""
    bounds = sorted((h for h in heads if h.kind in ("section", "tail")), key=lambda h: h.start)
    matches: list[tuple[int, int]] = []
    for i, head in enumerate(bounds):
        if limit is not None and len(matches) >= limit:
            break
        if head.kind != "section" or not head.title or not pattern.search(head.title):
            continue
        end = bounds[i + 1].start if i + 1 < len(bounds) else shown_end
        matches.append((head.start, min(end, shown_end)))
    return [(start, end) for start, end in matches if end - start >= MIN_PRICE_SECTION_CHARS]


def group_section(
    heads: Sequence[SectionHead], shown_end: int, pattern: re.Pattern[str]
) -> tuple[int, int] | None:
    """`[start, end)` of the first section whose title matches `pattern`; None when there is none
    or it is shorter than `MIN_PRICE_SECTION_CHARS` (research R-2).
    `group_sections` with limit 1."""
    sections = group_sections(heads, shown_end, pattern, 1)
    return sections[0] if sections else None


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


# Checks a field gets after `verify.check_field`, by field name (feature 16: another VAT
# rate in the shown text is a contradiction).
_AFTER_CHECK: dict[str, Callable[[FieldResult, verify.TextIndex], FieldResult]] = {
    "vat_rate": verify.check_rate_conflict,
}


def _ask_group(
    group: extraction_groups.ExtractionGroup,
    client: llm.ModelClient,
    cfg: ExtractionSettings,
    index: verify.TextIndex,
    heads: Sequence[SectionHead],
) -> tuple[list[FieldResult], float | None]:
    """The fields of `group` (in its order) and the time of its requests, None when none
    was sent (research R-1, R-2).

    The first request reads the group's sections (up to `group.max_sections`, joined by a blank
    line); when there are none, or that request found none of the group's fields, one request
    over the whole shown text follows (at most `MAX_GROUP_REQUESTS`). Every field goes through
    `verify.check_field`.
    """
    fields = group.fields
    sections = group_sections(heads, index.shown_end, group.section_title, group.max_sections)
    inputs: list[str] = []
    if sections:
        inputs.append("\n\n".join(index.text[start:end] for start, end in sections))
    too_long = _too_long(index, cfg)
    if too_long is None:
        inputs.append(index.text[: index.shown_end])
    if not inputs:
        return verify.failed_results(too_long or "", fields), None
    seconds = 0.0
    results: list[FieldResult] = []
    for text in inputs[:MAX_GROUP_REQUESTS]:
        messages = group.prompt.build_messages(text)
        started = time.monotonic()
        try:
            answer = client.extract(messages, group.answer)
        except llm.AnswerFormError:
            reason = f"ответ модели не по форме после {cfg.max_retries} повторов"
            return verify.failed_results(reason, fields), seconds + time.monotonic() - started
        except llm.ModelRequestError as exc:
            failed = verify.failed_results(str(exc), fields)
            return failed, seconds + time.monotonic() - started
        except llm.ModelUnavailable as exc:
            raise _GroupStopped(str(exc)) from exc
        seconds += time.monotonic() - started
        results = []
        for spec in fields:
            field_answer = getattr(answer, spec.name)
            checked = verify.check_field(spec, field_answer, index)
            # the model's own contradiction flag (groups whose answer carries it; feature 17
            # research R-6, feature 18 research R-1)
            flagged = (
                isinstance(field_answer, extraction_prompt.ConflictFieldAnswer)
                and field_answer.conflict
            )
            checked = verify.check_conflict(checked, flagged)
            after = _AFTER_CHECK.get(spec.name)
            results.append(checked if after is None else after(checked, index))
        if any(r.result is not Result.NOT_FOUND for r in results):
            break
    return results, seconds


# --- the stage state from its parts (feature 17, research R-1, data-model «Состояние») -------

# The parts of the extraction stage: the prototype, then the groups in the order of `GROUPS`.
# A part's reason pieces in the stage reason carry its prefix («<title>: »), the prototype's
# none, so that a later write of some parts replaces only theirs.
PROTOTYPE_PART = "prototype"
_PART_FIELDS: dict[str, frozenset[str]] = {
    PROTOTYPE_PART: frozenset(FIELD_NAMES),
    **{g.key: frozenset(f.name for f in g.fields) for g in extraction_groups.GROUPS},
}
_PART_PREFIX = {g.key: f"{g.title}: " for g in extraction_groups.GROUPS}
_STATE_RANK = {State.DONE: 0, State.NEEDS_REVIEW: 1, State.FAILED: 2}

Part = tuple[State, str | None]


def _reason_pieces(reason: str | None) -> list[str]:
    return [p for p in (reason or "").split("; ") if p]


def _part_of_piece(piece: str) -> str:
    return next((k for k, pre in _PART_PREFIX.items() if piece.startswith(pre)), PROTOTYPE_PART)


def stage_state(
    stored_state: str,
    stored_reason: str | None,
    failed_parts: Collection[str],
    new: Mapping[str, Part],
) -> Part:
    """The stage state after writing the parts `new` (by part key, reasons without prefix).

    The parts not in `new` keep their stored reason pieces; a kept part is `failed` when its
    rows hold a failed result (`failed_parts`) or, in a stored `failed` state, a piece of it
    is the reason of an exception (`_ERROR_PREFIX`: the last resort writes only the stage
    state, no failed rows), else `needs_review` when it has a reason.
    The state is the worst part (`failed` > `needs_review` > `done`), the reasons are joined
    by «; » in the order of the parts, each piece of a group with its prefix.
    """
    unknown = set(new) - set(_PART_FIELDS)
    if unknown:
        raise ValueError(f"неизвестная часть состояния: {', '.join(sorted(unknown))}")
    failed = set(failed_parts)
    kept: dict[str, list[str]] = {}
    for piece in _reason_pieces(stored_reason):
        key = _part_of_piece(piece)
        kept.setdefault(key, []).append(piece)
        if State(stored_state) is State.FAILED and piece.removeprefix(
            _PART_PREFIX.get(key, "")
        ).startswith(_ERROR_PREFIX):
            failed.add(key)  # failed with an exception, maybe without failed rows
    states: list[State] = []
    pieces: list[str] = []
    for key in _PART_FIELDS:
        if key in new:
            state, reason = new[key]
            prefix = _PART_PREFIX.get(key, "")
            own = [prefix + p for p in _reason_pieces(reason)]
        else:
            own = kept.get(key, [])
            state = (
                State.FAILED if key in failed
                else State.NEEDS_REVIEW if own else State.DONE
            )
        states.append(State(state))
        pieces.extend(own)
    return max(states, key=lambda s: _STATE_RANK[s]), "; ".join(pieces) or None


def _extract_document(
    conn: psycopg.Connection,
    settings: Settings,
    client: llm.ModelClient,
    run_id: int,
    doc_id: str,
    result: ExtractRun,
    *,
    backfill: Sequence[extraction_groups.ExtractionGroup] = (),
) -> None:
    """Extract one document; appends to `result` unless the model server stopped.

    `backfill` given: only the requests of these groups (a document whose prototype rows
    and other groups are kept, `backfill_due`); the stored parts of the stage state not
    written now stay (`stage_state`). Empty: the prototype and every group.
    """
    cfg = settings.extraction
    seconds: float | None = None
    prototype = not backfill
    # the groups in the order of `GROUPS`, after the prototype
    groups = tuple(backfill) or extraction_groups.GROUPS
    fields = EXTRACTED_FIELDS if prototype else tuple(f for g in groups for f in g.fields)
    try:
        index = _build_index(conn, doc_id)
        low_quality = _pages(conn, doc_id, ["low_recognition_quality"])
        unread = _pages(conn, doc_id, UNREAD_FLAGS)
        party = verify.PartyResult(found=False)
        results: list[FieldResult] = []
        prototype_state: Part | None = None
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
            prototype_state = verify.document_state(
                results,
                party,
                low_quality_pages=low_quality,
                unread_pages=unread,
                shown_last_page=index.shown_last_page,
                document_id=doc_id,
            )
        heads = _section_heads(conn, doc_id)
        group_states: dict[str, Part] = {}
        for each in groups:
            try:
                asked, group_seconds = _ask_group(each, client, cfg, index, heads)
            except _GroupStopped as stop:
                result.stopped = Stopped(doc_id, stop.reason)
                return
            if group_seconds is not None:
                seconds = (seconds or 0.0) + group_seconds
            results = [*results, *asked]
            group_states[each.key] = verify.document_state(
                asked,
                verify.PartyResult(found=False),
                low_quality_pages=low_quality,
                unread_pages=[],  # the prototype's part names them
                shown_last_page=index.shown_last_page,
                document_id=doc_id,
            )
        state, reason = store_groups(
            conn, doc_id, results, group_states, run_id, index.text_sha256,
            prototype_state=prototype_state,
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
            if sha is not None and prototype:
                store_document(conn, doc_id, results, state, reason, run_id, sha[0])
            elif sha is not None:  # the backfill: the failure is the groups' part, others stay
                state, reason = store_groups(
                    conn, doc_id, results, {g.key: (State.FAILED, reason) for g in groups},
                    run_id, sha[0],
                )
        except Exception as store_exc:  # last resort: record only the stage state
            reason = f"{reason}; запись результатов не удалась: {type(store_exc).__name__}"
            results = verify.failed_results(reason, fields)
            sha = None
        if sha is None:  # no stored text, or the write failed: only the stage state
            with conn.transaction():
                if not prototype:  # the backfill: the groups' part, the others stay
                    stages.lock(conn, doc_id, Stage.EXTRACTION)
                    stored = conn.execute(
                        "SELECT state, reason FROM stage_status"
                        " WHERE document_id = %s AND stage = %s",
                        (doc_id, Stage.EXTRACTION),
                    ).fetchone()
                    stored_state, stored_reason = stored or (State.PENDING, None)
                    state, reason = stage_state(
                        stored_state, stored_reason, set(),
                        {g.key: (State.FAILED, reason) for g in groups},
                    )
                stages.set_state(conn, doc_id, Stage.EXTRACTION, state, reason, run_id)
    result.documents.append(_summary(doc_id, _catalog_order(results), state, reason, seconds))


# Documents waiting for the backfill of one group (research R-1, data-model «Дозаполнение»):
# the rows of the prototype exist and are not failed (its control field), the extraction
# stage is not waiting for a new extraction (pending: the text changed, every request
# runs), and the group has no row that is not failed. Parameters: the control field, the
# stage, the pending state, the failed result and the group's field names (`group.fields`).
_GROUP_DUE: LiteralString = (
    "SELECT v.document_id FROM field_value v"
    " JOIN stage_status s ON s.document_id = v.document_id AND s.stage = %s"
    " WHERE v.field = %s AND v.result <> %s AND s.state <> %s"
    " AND NOT EXISTS (SELECT 1 FROM field_value g WHERE g.document_id = v.document_id"
    "  AND g.field = ANY(%s) AND g.result <> %s)"
)


def backfill_due(
    conn: psycopg.Connection, only: Collection[str] | None = None
) -> dict[str, list[extraction_groups.ExtractionGroup]]:
    """Documents that need only group requests → their missing groups in the order of
    `GROUPS` (asked together, the prototype untouched); limited to `only` when given."""
    due: dict[str, list[extraction_groups.ExtractionGroup]] = {}
    for group in extraction_groups.GROUPS:
        params = (
            Stage.EXTRACTION, PROTOTYPE_FIELDS[0].name, Result.FAILED, State.PENDING,
            [spec.name for spec in group.fields], Result.FAILED,
        )
        for (doc_id,) in conn.execute(_GROUP_DUE, params):
            if only is None or doc_id in only:
                due.setdefault(doc_id, []).append(group)
    return due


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
    backfill of groups (`backfill_due`: only the missing groups' requests, the rows and
    decisions of the prototype and the other groups stay), limited to `only` when given (an explicit
    selection with `only` is a ValueError). Nothing to extract → `run_id` None.
    `on_document(id, number, total)` is called before each document is extracted.
    A stopped model server ends the run with `stopped` set; the caller exits with code 2.
    """
    stages.check_selection(seqs, all_documents, only)
    # an explicit selection asks every request; the default one backfills missing groups only
    due = {} if seqs or all_documents else backfill_due(conn)
    chosen, skipped = stages.select_parsed_documents(
        conn, seqs, all_documents, only, stage=Stage.EXTRACTION, also_due_ids=set(due)
    )
    result = ExtractRun(skipped=skipped)
    if not chosen:
        return result
    client = llm.load_client(settings.extraction)
    served = client.check()
    run_settings = {
        "extraction": settings.settings_for_run()["extraction"],
        "prompt_sha256": extraction_prompt.prompt_sha256(),
        **{
            f"{group.key}_{name}": value
            for group in extraction_groups.GROUPS
            for name, value in (
                ("prompt_version", group.prompt.PROMPT_VERSION),
                ("prompt_sha256", group.prompt.prompt_sha256()),
            )
        },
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
    result.group_prompt_versions = {
        group.key: group.prompt.PROMPT_VERSION for group in extraction_groups.GROUPS
    }
    try:
        for number, doc_id in enumerate(chosen, 1):
            if on_document is not None:
                on_document(doc_id, number, len(chosen))
            _extract_document(
                conn, settings, client, run_id, doc_id, result,
                backfill=due.get(doc_id, ()),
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
def _parts(results: Sequence[FieldResult]) -> list[str]:
    """The parts (prototype, groups) whose fields `results` hold whole, one result per field;
    ValueError for any other set (data-model «Допустимые наборы записи»)."""
    counts = Counter(r.field for r in results)
    names = set(counts)
    parts = [key for key, part in _PART_FIELDS.items() if part <= names]
    covered = set().union(*(_PART_FIELDS[key] for key in parts))
    if not results or len(results) != len(counts) or names != covered:
        raise ValueError(
            "нужно ровно шесть полей прототипа и/или все поля групп целиком,"
            " по одному результату на поле"
        )
    return parts


def _rows(
    doc_id: str, results: Sequence[FieldResult], run_id: int, text_sha256: str
) -> tuple[list[str], list[tuple]]:
    """The field names of a complete set and its rows; ValueError before anything is written."""
    _parts(results)
    rows = [
        (
            doc_id, r.field, str(r.result), r.value_text, r.value_normalized, r.quote,
            r.quote_start, r.quote_end, r.clause_key, r.page,
            list(r.pages) if r.pages is not None else None, r.reason, r.proposed_value,
            r.proposed_quote, r.proposed_clause, text_sha256, run_id,
        )
        for r in results
    ]
    return [r.field for r in results], rows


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

    `results`: the prototype (six) and/or groups, each whole, one result per field (`_parts`),
    otherwise ValueError before anything is written; only the rows of those fields are
    replaced and `state`/`reason` are set as given (the failure of a whole document). A row
    the schema refuses (a CHECK of 0005, 0011 or 0012) rolls the whole document back: its
    previous rows and state stay (data-model.md «Состояние этапа»).
    """
    names, rows = _rows(doc_id, results, run_id, text_sha256)
    with conn.transaction():
        stages.lock(conn, doc_id, Stage.EXTRACTION)
        _replace_rows(conn, doc_id, names, rows)
        stages.set_state(conn, doc_id, Stage.EXTRACTION, state, reason, run_id)


def store_groups(
    conn: psycopg.Connection,
    doc_id: str,
    results: Sequence[FieldResult],
    group_states: Mapping[str, Part],
    run_id: int,
    text_sha256: str,
    *,
    prototype_state: Part | None = None,
) -> Part:
    """Replace the rows of the parts written now and set the stage state from all parts
    (research R-1, data-model «Состояние стадии», «Допустимые наборы записи»); returns it.

    `results` hold the prototype whole when `prototype_state` is given and each group of
    `group_states` (by group key, reason without prefix) whole, nothing else; otherwise
    ValueError before anything is written. In one transaction under the lock of the stage
    row: the stored reason pieces of the other parts and their failed rows are read, the
    rows of the written parts replaced, the state set (`stage_state`). Rows and decisions of
    the parts not written stay.
    """
    new = dict(group_states)
    if PROTOTYPE_PART in new:
        raise ValueError("состояние прототипа передаётся в prototype_state")
    if prototype_state is not None:
        new[PROTOTYPE_PART] = prototype_state
    if set(_parts(results)) != set(new):
        raise ValueError("поля записи не совпадают с частями состояния")
    names, rows = _rows(doc_id, results, run_id, text_sha256)
    with conn.transaction():
        stages.lock(conn, doc_id, Stage.EXTRACTION)
        stored = conn.execute(
            "SELECT state, reason FROM stage_status WHERE document_id = %s AND stage = %s",
            (doc_id, Stage.EXTRACTION),
        ).fetchone()
        failed_fields = {
            field for (field,) in conn.execute(
                "SELECT field FROM field_value WHERE document_id = %s AND result = %s",
                (doc_id, Result.FAILED),
            )
        }
        failed_parts = {k for k, part in _PART_FIELDS.items() if part & failed_fields}
        stored_state, stored_reason = stored if stored is not None else (State.PENDING, None)
        state, reason = stage_state(stored_state, stored_reason, failed_parts, new)
        _replace_rows(conn, doc_id, names, rows)
        stages.set_state(conn, doc_id, Stage.EXTRACTION, state, reason, run_id)
    return state, reason
