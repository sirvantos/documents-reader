"""Choosing the route of a question by cue words (feature 11, research R-2–R-4, R-7).

A pure function, no model and no database: `choose_route` sends a question to the table
answer (feature 10) when it counts, lists or asks about the existence of contracts by their
properties, and to the text answer (feature 09) otherwise. A contract named by its registry
id in the question, or given as `--document`, sends the question to the text answer in that
contract. Questions without any cue go to the text answer by default.

The decision holds codes and ids only, never a word of the question (FR-006).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from docreader.errors import UserError
from docreader.ids import format_document_id, parse_document_id

ROUTING_VERSION = "11.1"

GROUP_LABELS = {
    "count_contracts": "подсчёт договоров",
    "list_contracts": "перечень договоров",
    "any_contracts": "есть ли договоры",
    "contracts_filter": "договоры по условию",
    "existence": "есть ли условие",
    "content": "содержание условий",
}
TABLE_GROUPS = ("count_contracts", "list_contracts", "any_contracts", "contracts_filter")

_WORD = re.compile(r"\w+(?:-\w+)*")
_CONTRACT = re.compile(r"(договор|контракт|документ|соглашени)\w*")
_PLURAL = re.compile(r"(?:договор|контракт|документ)(?:ы|ов|ам|ами|ах)"
                     r"|соглашени(?:й|ям|ями|ях)")
_FILLERS = frozenset({
    "у", "нас", "всего", "всех", "все", "из", "них", "наших", "же", "еще", "именно",
    "только", "сейчас", "в", "базе", "реестре", "действующих",
})
_MAX_FILLERS = 3

_COUNT_WORDS = frozenset({
    "сколько", "скольких", "скольким", "сколькими", "количество", "число",
    "посчитай", "посчитайте", "подсчитай", "подсчитайте",
})
_KAKOI = frozenset({
    "какой", "какая", "какое", "какие", "каких", "каким", "какими", "каком", "какому",
    "какую", "какого",
})
_LIST_ANY_NUMBER = _KAKOI | {"покажи", "покажите", "найди", "найдите"}
_LIST_PLURAL = frozenset({
    "перечисли", "перечислите", "выведи", "выведите", "назови", "назовите", "список",
})
_EXIST_VERBS = frozenset({"есть", "имеются", "существуют"})
_FILTER_NEXT = frozenset({
    "с", "со", "где", "у", "которые", "которых", "дороже", "дешевле", "больше", "меньше",
})
_INTERROGATIVES = _KAKOI | _COUNT_WORDS | _LIST_PLURAL | {
    "что", "чем", "чему", "чего", "как", "каков", "какова", "каково", "каковы", "когда",
    "кто", "кого", "кому", "где", "куда", "откуда", "почему", "зачем", "покажи", "покажите",
    "найди", "найдите",
}
_EXISTENCE_STEMS = ("предусмотрен", "предусматр", "указан", "сказано", "говорится")

_SENTENCES = re.compile(r"[?.;!]+")
_CONJUNCTION = re.compile(
    r",?\s+(?:и|а также)\s+(?=(?:" + "|".join(sorted(_INTERROGATIVES, key=len, reverse=True))
    + r")\b)"
)
_DOCUMENT_ID = re.compile(r"(?<![\w-])d-\d{4,}(?![\w-])", re.IGNORECASE)


@dataclass(frozen=True)
class RouteDecision:
    """The route of one question (data-model.md)."""

    route: str  # table | text
    method: str  # cues | document | default | manual (chosen on the screen, feature 12f)
    group: str | None
    document_id: str | None
    document_source: str | None  # question | parameter
    second_part: bool
    counting_cue: str | None
    several_documents: bool
    version: str = ROUTING_VERSION

    def to_json(self) -> dict[str, object]:
        return asdict(self)

    def label(self) -> str | None:
        return GROUP_LABELS.get(self.group) if self.group else None


# --- cues ---------------------------------------------------------------------------


def _parts(question: str) -> list[list[str]]:
    text = question.lower().replace("ё", "е")
    parts: list[list[str]] = []
    for sentence in _SENTENCES.split(text):
        for piece in _CONJUNCTION.split(sentence):
            words = _WORD.findall(piece)
            if words:
                parts.append(words)
    return parts


def _contract_after(words: list[str], start: int, *, plural: bool) -> bool:
    """Whether a contract word follows `start` after at most three filler words."""
    for j in range(start, min(len(words), start + _MAX_FILLERS + 1)):
        word = words[j]
        if _CONTRACT.fullmatch(word):
            return not plural or bool(_PLURAL.fullmatch(word))
        if word not in _FILLERS:
            return False
    return False


def _table_cue(words: list[str]) -> str | None:
    """The table group of the earliest table cue in a part."""
    if len(words) > 1 and _PLURAL.fullmatch(words[0]) and words[1] in _FILTER_NEXT:
        return "contracts_filter"
    for i, word in enumerate(words):
        if word in _COUNT_WORDS and _contract_after(words, i + 1, plural=False):
            return "count_contracts"
        if word in _LIST_ANY_NUMBER and _contract_after(words, i + 1, plural=False):
            return "list_contracts"
        if word in _LIST_PLURAL and _contract_after(words, i + 1, plural=True):
            return "list_contracts"
        if (word in _EXIST_VERBS and i + 1 < len(words) and words[i + 1] == "ли"
                and _contract_after(words, i + 2, plural=True)):
            return "any_contracts"
    return None


def _text_cue(words: list[str]) -> str | None:
    """The text group of the earliest text cue in a part."""
    for i, word in enumerate(words):
        if word in _INTERROGATIVES:
            return "content"
        if word in {"есть", "имеется", "имеются"} and i + 1 < len(words) and words[i + 1] == "ли":
            return "existence"
        if word.startswith(_EXISTENCE_STEMS):
            return "existence"
    return None


def _by_cues(question: str) -> tuple[str, str | None, bool, str | None]:
    """(route, group, second part, counting cue) of a question by its cues (R-2, R-3)."""
    found: list[tuple[str, str]] = []  # (route, group) of each part with a cue
    for words in _parts(question):
        table = _table_cue(words)
        if table is not None:
            found.append(("table", table))
            continue
        text = _text_cue(words)
        if text is not None:
            found.append(("text", text))
    counting = next((g for r, g in found if r == "table"), None)
    if not found:
        return "text", None, False, counting
    route, group = found[0]
    second = any(r != route for r, _ in found[1:])
    return route, group, second, counting


def counting_cue(question: str) -> str | None:
    """The first table group anywhere in the question (R-3), or None."""
    return _by_cues(question)[3]


# --- documents ----------------------------------------------------------------------


def _document_ids(question: str) -> list[str]:
    ids: list[str] = []
    for match in _DOCUMENT_ID.finditer(question):
        doc = format_document_id(parse_document_id(match[0]))
        if doc not in ids:
            ids.append(doc)
    return ids


def choose_route(question: str, document: str | None = None) -> RouteDecision:
    """The route of `question` (research R-2–R-4); `document` is the `--document` given."""
    route, group, second, counting = _by_cues(question)
    ids = _document_ids(question)
    if document is not None:
        doc = format_document_id(parse_document_id(document))
        if len(ids) == 1 and ids[0] != doc:
            raise UserError(
                f"Договор в вопросе ({ids[0]}) и в --document ({doc}) разные — укажите один"
            )
        return RouteDecision("text", "document", group, doc, "parameter", second, counting,
                             False)
    if len(ids) == 1:
        return RouteDecision("text", "document", group, ids[0], "question", second, counting,
                             False)
    method = "cues" if group is not None else "default"
    return RouteDecision(route, method, group, None, None, second, counting, len(ids) > 1)


def manual_route(route: str, question: str, document: str | None) -> RouteDecision:
    """The route the analyst chose on the screen (feature 12f, research R-2).

    No cue decides anything: the decision only records the route, the contract of the
    «Договор» field (text route only, as `ask --document`) and the counting cue of the
    question, which the screen uses for its warning. `choose_route` never gives `manual`.
    """
    if route not in ("table", "text"):
        raise ValueError(f"unknown route: {route!r}")
    doc = None
    if route == "text" and document is not None and document.strip():
        doc = format_document_id(parse_document_id(document.strip()))
    return RouteDecision(
        route, "manual", None, doc, "parameter" if doc else None, False,
        counting_cue(question), False,
    )


_TABLE_NO_ANSWER = ("refused", "clarify", "unsupported")


def route_notes(
    decision: RouteDecision,
    *,
    passages: int | None,
    include_unreviewed: bool,
    table_outcome: str | None,
) -> list[str]:
    """Note codes of a routed question, in the fixed order (tests/unit/test_routing_render.py)."""
    notes: list[str] = []
    if decision.second_part:
        notes.append("second_part")
    if decision.method == "default":
        notes.append("default_route")
    if decision.method == "document" and decision.counting_cue is not None:
        notes.append("not_a_count")
    if decision.several_documents:
        notes.append("several_documents")
    if decision.route == "table" and passages is not None:
        notes.append("passages_ignored")
    if decision.route == "text" and include_unreviewed:
        notes.append("include_unreviewed_ignored")
    if decision.route == "table" and table_outcome in _TABLE_NO_ANSWER:
        notes.append("table_no_answer")
    return notes
