"""Data of the question window, built without Gradio and without the database (feature 12c).

Data model: specs/015-question-window/data-model.md («Типы `questionview`»); research R-2,
R-4, R-7, R-8. The texts come from the functions of `render.py` that print `docreader ask`,
so the window and the command show the same answer (12a FR-010, SC-002).
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from docreader import render
from docreader.answer_check import AnswerOutcome, CheckedClaim, ClaimStatus

if TYPE_CHECKING:
    from docreader.answer import Answer

# Characters that start Markdown markup anywhere in a line (research R-8).
_INLINE = re.compile(r"([\\`*_\[\]#|~!])")
# A line start that would make a list item, a heading underline or a thematic break.
_LINE_START = re.compile(r"^(\s*)([-+=])", re.MULTILINE)
# «1.» or «12)» at a line start would make an ordered list.
_ORDERED = re.compile(r"^(\s*\d+)([.)])", re.MULTILINE)


def md_text(text: str) -> str:
    """`text` shown literally in Markdown: no HTML, no markup, line breaks kept (R-8).

    Contract text, questions and answers go through here before they reach the page:
    a quote must never become a link, an image, a heading or a list.
    """
    escaped = _INLINE.sub(r"\\\1", text)
    escaped = _LINE_START.sub(r"\1\\\2", escaped)
    escaped = _ORDERED.sub(r"\1\\\2", escaped)
    return html.escape(escaped, quote=False)


@dataclass(frozen=True)
class Link:
    """Where a button leads: a range `[start, end)` of a contract's cleaned text."""

    document_id: str
    start: int
    end: int
    text_sha256: str | None
    label: str

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise ValueError(f"bad link range [{self.start}, {self.end})")


@dataclass(frozen=True)
class ClaimView:
    number: int
    text: str
    quote: str
    reference: str
    link: Link | None


@dataclass(frozen=True)
class UnconfirmedView:
    text: str
    reason: str


@dataclass(frozen=True)
class PassageView:
    marker: str
    clause_id: str
    pages: str
    label: str
    tail: str
    link: Link | None


@dataclass(frozen=True)
class AnswerView:
    question: str
    head: str
    outcome: AnswerOutcome
    warnings: list[str]
    confirmed: list[ClaimView]
    unconfirmed: list[UnconfirmedView]
    retry: str | None
    shown: list[PassageView]
    shown_open: bool
    provenance: str
    marks: list[str] = field(default_factory=list)


def _claim_view(
    number: int, claim: CheckedClaim, documents: Mapping[str, str], shas: Mapping[str, str]
) -> ClaimView:
    clause_id = claim.clause_id or ""
    document_id = documents.get(clause_id, clause_id.split("/", 1)[0])
    link = None
    if claim.start is not None and claim.end is not None:
        link = Link(
            document_id, claim.start, claim.end, shas.get(document_id), render.claim_place(claim)
        )
    return ClaimView(
        number, claim.text, claim.quote_text or "", render.claim_reference(claim), link
    )


def build_answer_view(
    answer: Answer, shas: Mapping[str, str], warnings: Sequence[str] = ()
) -> AnswerView:
    """The window's data of one answer; the answer itself is not changed."""
    documents = {passage.clause_id: passage.document_id for passage in answer.shown}
    confirmed = [
        _claim_view(number, claim, documents, shas)
        for number, claim in enumerate((c for c in answer.claims if c.confirmed), start=1)
    ]
    unconfirmed = [
        UnconfirmedView(
            claim.text,
            "нет цитаты" if claim.status == ClaimStatus.NO_QUOTE else "цитата не найдена",
        )
        for claim in answer.claims
        if not claim.confirmed
    ]
    shown: list[PassageView] = []
    for number, passage in enumerate(answer.shown, start=1):
        pages = render.pages_text(passage.first_page, passage.last_page)
        label = f"{passage.clause_id}, {pages}"
        shown.append(
            PassageView(
                "—" if passage.added_by_rule else f"{number}.",
                passage.clause_id,
                pages,
                passage.label,
                render.passage_tail(passage),
                Link(
                    passage.document_id,
                    passage.start,
                    passage.end,
                    shas.get(passage.document_id),
                    label,
                ),
            )
        )
    return AnswerView(
        question=answer.question,
        head=render.answer_head(answer),
        outcome=answer.outcome,
        warnings=[*warnings, *answer.warnings],
        confirmed=confirmed,
        unconfirmed=unconfirmed,
        retry=render.retry_line(answer),
        shown=shown,
        shown_open=answer.outcome == AnswerOutcome.NOT_FOUND,
        provenance=render.provenance_line(answer),
        marks=[],
    )


def mark_entry(
    view: AnswerView, recorded: Mapping[str, str], current: Mapping[str, str]
) -> AnswerView:
    """Research R-7: a removed contract loses its links, a re-read one is flagged."""
    marks = list(view.marks)
    removed: set[str] = set()
    for document_id in sorted(recorded):
        if document_id not in current:
            removed.add(document_id)
            marks.append(f"Договор {document_id} удалён из реестра; его ссылки недоступны.")
        elif current[document_id] != recorded[document_id]:
            marks.append(
                f"Ответ устарел: договор {document_id} прочитан заново после ответа;"
                " выделение может не совпадать."
            )
    if not marks and not removed:
        return view

    def keep(link: Link | None) -> Link | None:
        return None if link is not None and link.document_id in removed else link

    return replace(
        view,
        confirmed=[replace(c, link=keep(c.link)) for c in view.confirmed],
        shown=[replace(p, link=keep(p.link)) for p in view.shown],
        marks=marks,
    )
