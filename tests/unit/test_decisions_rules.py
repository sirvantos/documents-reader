"""The rule which values an analyst may decide, and the shown state of a field (12e, T002).

research R-4, R-6; data-model.md «`Action`», «`Shown`»; FR-001, FR-005, FR-013.
"""

from __future__ import annotations

import ast
import itertools
from pathlib import Path

import pytest
from gradio.utils import deep_hash

from docreader import check_queue, decisions
from docreader.decisions import Action, Shown, allowed_actions

STATUSES = ("accepted", "needs_review", "rejected", "not_found")
RESULTS = ("found", "not_found", "rejected", "failed")


DECISIONS = (None, "confirm", "correct", "absent")


def _expected(status: str, result: str, decision: str | None, stale: bool) -> set[Action]:
    if stale:
        return set()
    if decision is None and status not in ("needs_review", "rejected"):
        return set()
    out = {Action.CORRECT, Action.ABSENT}
    if decision is not None:
        out.add(Action.UNDO)
    if result == "found":
        out.add(Action.CONFIRM)
    # the decision already taken is not offered again (analyst, 2026-12-08); a correction
    # stays open: it may give another value
    if decision in ("confirm", "absent"):
        out.discard(Action(decision))
    return out


@pytest.mark.parametrize(
    ("status", "result", "decision", "stale"),
    list(itertools.product(STATUSES, RESULTS, DECISIONS, (False, True))),
)
def test_every_combination(status: str, result: str, decision: str | None, stale: bool) -> None:
    got = allowed_actions(status, result, decision=decision, stale=stale)
    assert isinstance(got, frozenset)
    assert set(got) == _expected(status, result, decision, stale)


def test_named_cases() -> None:
    assert allowed_actions("needs_review", "found", decision=None, stale=False) == {
        Action.CONFIRM, Action.CORRECT, Action.ABSENT,
    }
    # nothing to confirm when the system found nothing (feature 06: agree_without_value)
    assert allowed_actions("needs_review", "not_found", decision=None, stale=False) == {
        Action.CORRECT, Action.ABSENT,
    }
    assert allowed_actions("rejected", "rejected", decision=None, stale=False) == {
        Action.CORRECT, Action.ABSENT,
    }
    # accepted and not found without a decision: view only (clarification 2026-12-07)
    assert allowed_actions("accepted", "found", decision=None, stale=False) == frozenset()
    assert allowed_actions("not_found", "not_found", decision=None, stale=False) == (
        frozenset()
    )
    # a decision can be changed or undone, whatever status it gave
    assert allowed_actions("accepted", "found", decision="correct", stale=False) == {
        Action.CONFIRM, Action.CORRECT, Action.ABSENT, Action.UNDO,
    }
    assert allowed_actions("needs_review", "found", decision="confirm", stale=True) == (
        frozenset()
    )


def test_taken_decision_not_offered_again() -> None:
    # confirmed: no second «Подтвердить» (analyst, 2026-12-08)
    assert allowed_actions("accepted", "found", decision="confirm", stale=False) == {
        Action.CORRECT, Action.ABSENT, Action.UNDO,
    }
    # «в договоре нет» taken: no second «В договоре нет»
    assert allowed_actions("not_found", "found", decision="absent", stale=False) == {
        Action.CONFIRM, Action.CORRECT, Action.UNDO,
    }
    # corrected: another correction may give another value
    assert Action.CORRECT in allowed_actions("accepted", "found", decision="correct", stale=False)


def test_action_values() -> None:
    assert [a.value for a in Action] == ["confirm", "correct", "absent", "undo"]


def _shown(**changes: object) -> Shown:
    base: dict[str, object] = {
        "document_id": "D-0001", "field": "amount_with_vat", "system_result": "found",
        "system_normalized": "1250000.00", "status": "needs_review",
        "flags": ("document_needs_review",), "decision_kind": None, "decision_normalized": None,
    }
    base.update(changes)
    return Shown(**base)  # type: ignore[arg-type]


def test_shown_is_frozen_hashable_and_compares_all_fields() -> None:
    a = _shown()
    assert a == _shown()
    assert hash(a) == hash(_shown())
    deep_hash(a)
    with pytest.raises(AttributeError):
        a.status = "accepted"  # type: ignore[misc]
    for name, other in (
        ("document_id", "D-0002"), ("field", "contract_number"), ("system_result", "rejected"),
        ("system_normalized", "1.00"), ("status", "accepted"), ("flags", ()),
        ("decision_kind", "confirm"), ("decision_normalized", "2.00"),
    ):
        assert _shown(**{name: other}) != a, name


def test_decision_moved_but_still_importable_from_check_queue() -> None:
    assert check_queue.Decision is decisions.Decision
    d = decisions.Decision(decisions.DecisionKind.CORRECT, "1 руб.", "1.00", "5.2")
    assert (d.kind, d.value_text, d.value_normalized, d.clause_key) == (
        "correct", "1 руб.", "1.00", "5.2",
    )


def test_module_does_not_import_gradio() -> None:
    tree = ast.parse(Path(decisions.__file__).read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert "gradio" not in names
