"""Outcomes of evaluation cases, totals and the comparison of records (feature 02).

Pure functions, no database (research R-7, R-12, R-13). The enums equal the CHECK
constraints of `0007_evaluation.sql`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from docreader import catalog
from docreader.gold import GoldState
from docreader.values import same_value


class Outcome(StrEnum):
    """The outcome of one pair «document, field» (research R-7)."""

    CORRECT = "correct"
    WRONG = "wrong"
    MISSED = "missed"
    INVENTED = "invented"
    UNLABELED = "unlabeled"
    NO_RESULT = "no_result"
    MANUAL = "manual"


class BlindOutcome(StrEnum):
    """A blind value against the reviewed one (research R-10)."""

    SAME = "same"
    DIFFERS = "differs"
    BLIND_ONLY = "blind_only"
    REVIEWED_ONLY = "reviewed_only"


class EvalStage(StrEnum):
    """What a record of the results table compared."""

    FIELDS = "fields"
    RULES = "rules"
    SEARCH_PLAIN = "search_plain"
    SEARCH_RERANK = "search_rerank"
    GOLD_BLIND = "gold_blind"
    CHECKS = "checks"
    HIGHLIGHT = "highlight"
    REVIEW_TIME = "review_time"


# The two stages of the search measurement, in the order they are written and shown.
SEARCH_STAGES: tuple[str, ...] = (EvalStage.SEARCH_PLAIN.value, EvalStage.SEARCH_RERANK.value)


class CheckOutcome(StrEnum):
    """A pair of the rule usefulness report: in the queue or not × right or wrong (06 R-10)."""

    QUEUED_WRONG = "queued_wrong"
    QUEUED_RIGHT = "queued_right"
    ACCEPTED_WRONG = "accepted_wrong"
    ACCEPTED_RIGHT = "accepted_right"


_RIGHT = (Outcome.CORRECT,)
_WRONG = (Outcome.WRONG, Outcome.MISSED, Outcome.INVENTED)


def check_outcome(gold: Outcome, queued: bool) -> CheckOutcome | None:
    """The report outcome of a pair; None when the pair is outside the report (06 R-10)."""
    if gold in _RIGHT:
        return CheckOutcome.QUEUED_RIGHT if queued else CheckOutcome.ACCEPTED_RIGHT
    if gold in _WRONG:
        return CheckOutcome.QUEUED_WRONG if queued else CheckOutcome.ACCEPTED_WRONG
    return None


@dataclass(frozen=True)
class CheckCase:
    """One pair of the report: its outcome and the rules that fired (were violated) on it."""

    document_id: str
    field: str
    outcome: CheckOutcome
    fired: tuple[str, ...]


def check_metrics(cases: Sequence[CheckCase]) -> dict[str, Any]:
    """Per rule, per field (catalog order) and overall counts of the usefulness report."""
    wrong = (CheckOutcome.QUEUED_WRONG, CheckOutcome.ACCEPTED_WRONG)
    right = (CheckOutcome.QUEUED_RIGHT, CheckOutcome.ACCEPTED_RIGHT)

    def counts(part: Sequence[CheckCase]) -> dict[str, int]:
        return {
            "wrong": sum(c.outcome in wrong for c in part),
            "wrong_in_queue": sum(c.outcome is CheckOutcome.QUEUED_WRONG for c in part),
            "right": sum(c.outcome in right for c in part),
            "right_in_queue": sum(c.outcome is CheckOutcome.QUEUED_RIGHT for c in part),
        }

    rules: dict[str, dict[str, int]] = {}
    for c in cases:
        for rule in c.fired:
            entry = rules.setdefault(rule, {"fired": 0, "fired_on_wrong": 0})
            entry["fired"] += 1
            entry["fired_on_wrong"] += c.outcome in wrong
    names = sorted({c.field for c in cases}, key=lambda n: _catalog_index(n))
    return {
        "rules": rules,
        "fields": [{"field": n, **counts([c for c in cases if c.field == n])} for n in names],
        "overall": {"pairs": len(cases), **counts(cases)},
    }


# --- the pair outcome (research R-7) -------------------------------------------------------

# Flags of a case: why there is no result, or a rejected system value.
REJECTED = "rejected"
NOT_RUN = "not_run"
FAILED = "failed"
STALE = "stale"
NOT_EXTRACTED = "not_extracted"

SCORED: tuple[Outcome, ...] = (Outcome.CORRECT, Outcome.WRONG, Outcome.MISSED, Outcome.INVENTED)


@dataclass(frozen=True)
class GoldValue:
    """A marked gold pair: a value with its normalized variants, or absent."""

    state: GoldState
    normalized: tuple[str, ...]


@dataclass(frozen=True)
class SystemValue:
    """What a stage gave for a pair: `found` (with its normalized value), `not_found`,
    `rejected` or `failed`; `stale` — the result was obtained on another text."""

    result: str
    normalized: str | None
    stale: bool = False


@dataclass(frozen=True)
class CaseOutcome:
    outcome: Outcome
    flags: tuple[str, ...] = ()


def field_outcome(
    field_: catalog.CatalogField,
    gold: GoldValue | None,
    system: SystemValue | None,
    *,
    extracted: bool,
) -> CaseOutcome:
    """The outcome of one pair by the table of research R-7, top row first."""
    if not catalog.auto_compared(field_):
        return CaseOutcome(Outcome.MANUAL)
    if gold is None:
        return CaseOutcome(Outcome.UNLABELED)
    if not extracted:
        return CaseOutcome(Outcome.NO_RESULT, (NOT_EXTRACTED,))
    if system is None:
        return CaseOutcome(Outcome.NO_RESULT, (NOT_RUN,))
    if system.result == "failed":
        return CaseOutcome(Outcome.NO_RESULT, (FAILED,))
    if system.stale:
        return CaseOutcome(Outcome.NO_RESULT, (STALE,))
    flags = (REJECTED,) if system.result == "rejected" else ()
    given = system.result == "found" and system.normalized is not None
    if gold.state is GoldState.ABSENT:
        return CaseOutcome(Outcome.INVENTED) if given else CaseOutcome(Outcome.CORRECT, flags)
    if not given:
        return CaseOutcome(Outcome.MISSED, flags)
    assert system.normalized is not None
    if any(same_value(field_, variant, system.normalized) for variant in gold.normalized):
        return CaseOutcome(Outcome.CORRECT)
    return CaseOutcome(Outcome.WRONG)


# --- totals -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class FieldCase:
    """One pair with its outcome; `extracted` — the stage extracts this field at all."""

    document_id: str
    field: str
    outcome: CaseOutcome
    extracted: bool = True


@dataclass(frozen=True)
class OutcomeCounts:
    counts: dict[Outcome, int]

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def scored(self) -> int:
        """Marked pairs with a result: the denominator of the shares."""
        return sum(self.counts[o] for o in SCORED)

    def share(self, outcome: Outcome) -> float | None:
        return self.counts[outcome] / self.scored if self.scored else None


def _count(cases: Sequence[FieldCase]) -> OutcomeCounts:
    counts = dict.fromkeys(Outcome, 0)
    for c in cases:
        counts[c.outcome.outcome] += 1
    return OutcomeCounts(counts)


@dataclass(frozen=True)
class FieldTotals:
    field: str
    counts: OutcomeCounts


@dataclass(frozen=True)
class Totals:
    overall: OutcomeCounts
    fields: list[FieldTotals] = field(default_factory=list)  # extracted, worst first
    not_extracted: list[FieldTotals] = field(default_factory=list)  # catalog order


def _catalog_index(name: str) -> int:
    order = {f.name: i for i, f in enumerate(catalog.CATALOG)}
    return order.get(name, len(order))


def totals(cases: Sequence[FieldCase]) -> Totals:
    """Counts per field and overall; the sum equals the number of pairs (SC-002)."""
    by_field: dict[str, list[FieldCase]] = {}
    for c in cases:
        by_field.setdefault(c.field, []).append(c)
    extracted: list[FieldTotals] = []
    other: list[FieldTotals] = []
    for name, group in by_field.items():
        item = FieldTotals(name, _count(group))
        (extracted if all(c.extracted for c in group) else other).append(item)

    def worst_first(t: FieldTotals) -> tuple[int, float, int, int]:
        share = t.counts.share(Outcome.CORRECT)
        return (
            share is None,
            share if share is not None else 0.0,
            -t.counts.counts[Outcome.INVENTED],
            _catalog_index(t.field),
        )

    extracted.sort(key=worst_first)
    other.sort(key=lambda t: _catalog_index(t.field))
    return Totals(_count(cases), extracted, other)


# --- comparison of two records (research R-13) ------------------------------------------------

NOT_FOUND_PLACE = "не найден"
EXCLUDED = "excluded"
CONFIRMED = "confirmed"  # blind case: the reviewed value confirmed a system value
_MISSING = "—"
# A smaller rank is better (principle IV: invented is worse than missed).
_FIELD_RANK = {Outcome.CORRECT: 0, Outcome.MISSED: 1, Outcome.WRONG: 2, Outcome.INVENTED: 3}
_BLIND_RANK = {
    BlindOutcome.SAME: 0, BlindOutcome.BLIND_ONLY: 1, BlindOutcome.REVIEWED_ONLY: 1,
    BlindOutcome.DIFFERS: 2,
}
_CHECK_RANK = {
    CheckOutcome.ACCEPTED_RIGHT: 0, CheckOutcome.QUEUED_WRONG: 1,
    CheckOutcome.QUEUED_RIGHT: 2, CheckOutcome.ACCEPTED_WRONG: 3,
}


@dataclass(frozen=True)
class StoredCase:
    """One `eval_case` row as the comparison needs it."""

    case_key: str
    outcome: str | None
    place: int | None
    gold_sha: str
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class RecordView:
    stage: EvalStage
    metrics: dict[str, Any]
    gold_version: str | None
    cases: dict[str, StoredCase]


@dataclass(frozen=True)
class CaseChange:
    case_key: str
    before: str
    after: str


@dataclass(frozen=True)
class Comparison:
    metrics: dict[str, tuple[float, float]]  # dotted key → (a, b), numeric leaves only
    better: list[CaseChange]
    worse: list[CaseChange]
    outside: list[CaseChange]  # to or from an unscored outcome, or in one record only
    by_gold: list[CaseChange]  # the gold value of the case changed between the records
    gold_differs: bool
    unknown: int = 0  # changed cases left out because an outcome is not a known value


def _numbers(data: Any, prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            out.update(_numbers(value, f"{prefix}{key}."))
    elif isinstance(data, list):
        # a list of per-field dicts (stored so by older records too) is keyed by `field`
        for item in data:
            if isinstance(item, dict) and isinstance(item.get("field"), str):
                rest = {k: v for k, v in item.items() if k != "field"}
                out.update(_numbers(rest, f"{prefix}{item['field']}."))
    elif isinstance(data, (int, float)) and not isinstance(data, bool):
        out[prefix.rstrip(".")] = data
    return out


def metric_numbers(data: Any) -> dict[str, float]:
    """The numeric leaves of a metrics dict by dotted key.

    A list of per-field dicts is keyed by the `field` of each item.
    """
    return _numbers(data)


def _shown(stage: EvalStage, case: StoredCase | None) -> str:
    if case is None:
        return _MISSING
    if stage in SEARCH_STAGES:
        if EXCLUDED in case.flags:
            return "вне метрик"
        return str(case.place) if case.place is not None else NOT_FOUND_PLACE
    return case.outcome or _MISSING


def _rank(stage: EvalStage, case: StoredCase) -> int | None:
    """The rank of a case, or None when it is outside the comparison.

    Raises ValueError when the outcome is not a known value (the caller counts it); a case
    with no outcome is only outside, as before.
    """
    if stage in SEARCH_STAGES:
        if EXCLUDED in case.flags:
            return None
        return case.place if case.place is not None else 10**9
    if case.outcome is None:
        return None
    if stage is EvalStage.GOLD_BLIND:
        return _BLIND_RANK[BlindOutcome(case.outcome)]
    if stage is EvalStage.CHECKS:
        return _CHECK_RANK[CheckOutcome(case.outcome)]
    return _FIELD_RANK.get(Outcome(case.outcome))


def compare(a: RecordView, b: RecordView) -> Comparison:
    """Differences of two records of one stage; every changed case exactly once (SC-005)."""
    if a.stage is not b.stage:
        raise ValueError(f"записи разных этапов: {a.stage.value} и {b.stage.value}")
    na, nb = _numbers(a.metrics), _numbers(b.metrics)
    metrics = {k: (na[k], nb[k]) for k in sorted(na.keys() & nb.keys())}
    better: list[CaseChange] = []
    worse: list[CaseChange] = []
    outside: list[CaseChange] = []
    by_gold: list[CaseChange] = []
    unknown = 0
    for key in sorted(a.cases.keys() | b.cases.keys()):
        ca, cb = a.cases.get(key), b.cases.get(key)
        before, after = _shown(a.stage, ca), _shown(b.stage, cb)
        if ca is None or cb is None:
            outside.append(CaseChange(key, before, after))
            continue
        if before == after:
            continue
        change = CaseChange(key, before, after)
        if ca.gold_sha != cb.gold_sha:
            by_gold.append(change)
            continue
        try:
            ra, rb = _rank(a.stage, ca), _rank(b.stage, cb)
        except ValueError:
            unknown += 1
            outside.append(change)
            continue
        if ra is None or rb is None or ra == rb:
            outside.append(change)
        elif rb < ra:
            better.append(change)
        else:
            worse.append(change)
    return Comparison(
        metrics, better, worse, outside, by_gold, a.gold_version != b.gold_version, unknown
    )


# --- search places and metrics (research R-12) ------------------------------------------------


def search_place(found_clause_ids: Sequence[str], correct_keys: Sequence[str]) -> int | None:
    """The place (from 1) of the first result whose clause key is one of the correct ones
    (exact match: neither the parent clause nor a subclause counts), or None."""
    wanted = set(correct_keys)
    for place, clause_id in enumerate(found_clause_ids, start=1):
        if clause_id.split("/", 1)[-1] in wanted:
            return place
    return None


@dataclass(frozen=True)
class SearchCase:
    question_key: str
    place: int | None
    excluded: bool  # no answer, kind «table» or no clause given: outside the metrics


@dataclass(frozen=True)
class SearchMetrics:
    participating: int
    excluded: int
    first: int
    top5: int
    not_found: int
    median_place: float | None  # over found questions only

    @property
    def share_first(self) -> float | None:
        return self.first / self.participating if self.participating else None

    @property
    def share_top5(self) -> float | None:
        return self.top5 / self.participating if self.participating else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "participating": self.participating, "excluded": self.excluded,
            "first": self.first, "top5": self.top5, "not_found": self.not_found,
            "median_place": self.median_place, "share_first": self.share_first,
            "share_top5": self.share_top5,
        }


def search_metrics(cases: Sequence[SearchCase]) -> SearchMetrics:
    """Shares at the first place and in the first five over the participating questions
    («не найден» in the denominator), the median place over the found ones."""
    counted = [c for c in cases if not c.excluded]
    places = sorted(c.place for c in counted if c.place is not None)
    median: float | None = None
    if places:
        mid = len(places) // 2
        median = places[mid] if len(places) % 2 else (places[mid - 1] + places[mid]) / 2
    return SearchMetrics(
        len(counted), len(cases) - len(counted),
        sum(1 for p in places if p == 1), sum(1 for p in places if p <= 5),
        len(counted) - len(places), median,
    )
