"""The lines of `docreader check undo` (feature 12e, T006; contracts/review.md §4)."""

from __future__ import annotations

import json

from docreader.decisions import UndoResult
from docreader.render import render_check_undo_json, render_check_undo_text, status_word


def test_undone() -> None:
    r = UndoResult("D-0007", "amount_with_vat", True, "needs_review")
    assert render_check_undo_text(r) == (
        "D-0007 amount_with_vat: решение отменено; статус: требует просмотра"
    )
    assert status_word("needs_review") == "требует просмотра"


def test_undone_to_another_status() -> None:
    r = UndoResult("D-0007", "contract_end_date", True, "accepted")
    assert render_check_undo_text(r) == (
        f"D-0007 contract_end_date: решение отменено; статус: {status_word('accepted')}"
    )


def test_nothing_to_undo() -> None:
    r = UndoResult("D-0007", "amount_with_vat", False, "needs_review")
    assert render_check_undo_text(r) == (
        "D-0007 amount_with_vat: решения не было, ничего не изменено"
    )


def test_json() -> None:
    r = UndoResult("D-0007", "amount_with_vat", True, "needs_review")
    assert json.loads(render_check_undo_json(r)) == {
        "document_id": "D-0007", "field": "amount_with_vat", "had_decision": True,
        "status": "needs_review",
    }
