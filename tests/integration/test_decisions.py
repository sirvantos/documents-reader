# ruff: noqa: F811 - tests take the imported `docs` and `settings` fixtures as parameters
"""Decisions of the analyst: the one write, the screen's decide and undo (12e, T003–T004).

research R-1–R-6; contracts/review.md §1; FR-003–FR-007, FR-013. On the feature 06 check
contracts (decision_fixtures): `check-vat` has `amount_with_vat` in review with a found
value, `check-noamount` has `amount_with_vat` in review without a value, `check-clean` has
every field accepted. Their clauses «2.1» and «5.1» exist in the parse.
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import psycopg
import pytest

from docreader import catalog, checks, decisions, stages, values
from docreader.checks import DecisionKind
from docreader.decisions import (
    Conflict,
    Decision,
    DecisionRejected,
    Shown,
    UndoResult,
    check_clause,
    current,
    decide,
    normalize_correction,
    store_decision,
    typed_decision,
    undo,
)
from docreader.errors import DocreaderError, UserError
from docreader.stages import Stage
from tests.integration.decision_fixtures import (  # noqa: F401  (fixtures)
    counts,
    decision_of,
    docs,
    settings,
    status_of,
)

GROSS = "amount_with_vat"
END = "contract_end_date"
SHA = "b" * 64
CONFIRM = Decision(DecisionKind.CONFIRM, None, None, None)
ABSENT = Decision(DecisionKind.ABSENT, None, None, None)


# --- typed decisions and the one write (T003) ---------------------------------------------


def test_normalize_correction_is_the_catalog_normalisation() -> None:
    d = normalize_correction(GROSS, "  1 200 000,00 ", None)
    assert d == Decision(
        DecisionKind.CORRECT, "1 200 000,00",
        values.normalize_field(catalog.field(GROSS), "1 200 000,00"), None,
    )


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_correction_is_refused(text: str) -> None:
    with pytest.raises(DecisionRejected) as exc:
        normalize_correction(GROSS, text, None)
    assert exc.value.code == "empty"
    assert "Пустое" in str(exc.value)


def test_correction_of_another_kind_is_refused_with_the_kind_named() -> None:
    with pytest.raises(DecisionRejected) as exc:
        normalize_correction(END, "32.13.2025", None)
    assert exc.value.code == "kind_invalid"
    assert "дата" in str(exc.value)


@pytest.mark.parametrize("clause", ["2.1", "D-0001/2.1", " 2.1 "])
def test_clause_of_the_document_is_kept(db, docs, clause: str) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    d = typed_decision(db, doc, GROSS, "1 200 000,00", clause.replace("D-0001", doc))
    assert d.clause_key == "2.1"
    assert d.value_normalized == "1200000.00"


def test_clause_not_in_the_document_is_refused(db, docs) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(DecisionRejected) as exc:
        typed_decision(db, docs["check-vat"], GROSS, "1 200 000,00", "9.9")
    assert exc.value.code == "clause_unknown"
    assert "9.9" in str(exc.value)
    check_clause(db, docs["check-vat"], None)  # no clause: nothing to check


def test_store_decision_inserts_replaces_and_does_not_recheck(db, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    before = db.execute(
        "SELECT status, flags FROM field_status WHERE document_id = %s AND field = %s",
        (doc, GROSS),
    ).fetchone()
    with db.transaction():
        store_decision(db, doc, GROSS, Decision(DecisionKind.CONFIRM, None, None, None),
                       "found", "1250000.00", None)
    assert decision_of(db, doc, GROSS) == (
        "confirm", None, None, None, "found", "1250000.00", None)
    with db.transaction():
        store_decision(db, doc, GROSS, Decision(DecisionKind.CORRECT, "1 200 000,00",
                                                "1200000.00", "2.1"),
                       "found", "1250000.00", SHA)
    assert decision_of(db, doc, GROSS) == (
        "correct", "1 200 000,00", "1200000.00", "2.1", "found", "1250000.00", SHA)
    assert db.execute("SELECT count(*) FROM field_decision").fetchone()[0] == 1
    after = db.execute(
        "SELECT status, flags FROM field_status WHERE document_id = %s AND field = %s",
        (doc, GROSS),
    ).fetchone()
    assert after == before  # no recheck: the caller does it


def test_only_decisions_writes_field_decision() -> None:
    src = Path(__file__).resolve().parents[2] / "src" / "docreader"
    found = subprocess.run(
        ["grep", "-rlE", "--include=*.py",
         "(INSERT INTO|DELETE FROM|UPDATE) field_decision", str(src)],
        capture_output=True, text=True, check=False,
    ).stdout.split()
    assert [Path(p).name for p in found] == ["decisions.py"]


# --- the screen's decide and undo (T004) ---------------------------------------------------


def _row(db, doc: str, field: str) -> tuple:  # type: ignore[no-untyped-def]
    return db.execute(
        "SELECT v.result, v.value_normalized, s.status, s.flags, d.kind, d.value_normalized"
        " FROM field_value v JOIN field_status s USING (document_id, field)"
        " LEFT JOIN field_decision d USING (document_id, field)"
        " WHERE v.document_id = %s AND v.field = %s",
        (doc, field),
    ).fetchone()


def test_current_is_the_stored_row(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    result, normalized, status, flags, kind, decided = _row(db, doc, GROSS)
    assert shown == Shown(doc, GROSS, result, normalized, status, tuple(flags), kind, decided)
    assert (shown.status, shown.system_result, shown.decision_kind) == (
        "needs_review", "found", None)


def test_confirm(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    after = decide(db, settings, shown, CONFIRM)
    assert status_of(db, doc, GROSS)[0] == "accepted"
    assert "human_confirmed" in status_of(db, doc, GROSS)[2]
    assert decision_of(db, doc, GROSS) == (
        "confirm", None, None, None, "found", shown.system_normalized, None)
    assert after == current(db, settings, doc, GROSS)
    assert after.status == "accepted" and after.decision_kind == "confirm"


def test_correct_keeps_the_system_value(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    before = db.execute(
        "SELECT * FROM field_value WHERE document_id = %s ORDER BY field", (doc,)).fetchall()
    decision = typed_decision(db, doc, GROSS, "1 200 000,00", "2.1")
    decide(db, settings, current(db, settings, doc, GROSS), decision)
    assert status_of(db, doc, GROSS)[0] == "accepted"
    assert "human_corrected" in status_of(db, doc, GROSS)[2]
    assert decision_of(db, doc, GROSS)[:4] == ("correct", "1 200 000,00", "1200000.00", "2.1")
    assert db.execute(
        "SELECT * FROM field_value WHERE document_id = %s ORDER BY field", (doc,)
    ).fetchall() == before


def test_absent(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-date"]
    decide(db, settings, current(db, settings, doc, END), ABSENT)
    assert status_of(db, doc, END)[0] == "not_found"
    assert "human_absent" in status_of(db, doc, END)[2]


def test_nothing_to_confirm_without_a_value(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-noamount"]
    shown = current(db, settings, doc, GROSS)
    assert shown.status == "needs_review" and shown.system_result != "found"
    before = counts(db)
    with pytest.raises(DecisionRejected) as exc:
        decide(db, settings, shown, CONFIRM)
    assert exc.value.code == "not_allowed"
    assert counts(db) == before


def test_no_decision_on_an_accepted_field(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-clean"]
    shown = current(db, settings, doc, GROSS)
    assert shown.status == "accepted"
    for decision in (CONFIRM, ABSENT, typed_decision(db, doc, GROSS, "1 200 000,00", None)):
        with pytest.raises(DecisionRejected) as exc:
            decide(db, settings, shown, decision)
        assert exc.value.code == "not_allowed"
    assert decision_of(db, doc, GROSS) is None


def test_the_same_decision_twice_is_refused(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    # the decision already taken is not offered again (analyst, 2026-12-08)
    doc = docs["check-vat"]
    for decision in (CONFIRM, ABSENT):
        after = decide(db, settings, current(db, settings, doc, GROSS), decision)
        before = counts(db)
        with pytest.raises(DecisionRejected) as exc:
            decide(db, settings, after, decision)
        assert exc.value.code == "not_allowed"
        assert counts(db) == before
        assert decision_of(db, doc, GROSS)[0] == decision.kind.value


def test_a_changed_decision_replaces_the_old_one(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    after = decide(db, settings, current(db, settings, doc, GROSS), CONFIRM)
    decide(db, settings, after, ABSENT)
    assert decision_of(db, doc, GROSS)[0] == "absent"
    assert status_of(db, doc, GROSS)[0] == "not_found"
    assert db.execute("SELECT count(*) FROM field_decision").fetchone()[0] == 1


def test_conflict_when_decided_meanwhile(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    decide(db, settings, shown, CONFIRM)  # «another tab»
    before = counts(db)
    with pytest.raises(Conflict) as exc:
        decide(db, settings, shown, ABSENT)
    assert "уже изменилось" in str(exc.value)
    assert counts(db) == before
    assert decision_of(db, doc, GROSS)[0] == "confirm"


def test_conflict_when_the_system_value_changed(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    db.execute(
        "UPDATE field_value SET value_normalized = '1.00' WHERE document_id = %s AND field = %s",
        (doc, GROSS),
    )
    with pytest.raises(Conflict):
        decide(db, settings, shown, CONFIRM)
    assert decision_of(db, doc, GROSS) is None


def test_one_transaction(db, settings, docs, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)

    def broken(*args: object, **kwargs: object) -> int:
        raise RuntimeError("recheck failed")

    monkeypatch.setattr(decisions.checks, "recheck", broken)
    before = counts(db)
    with pytest.raises(RuntimeError):
        decide(db, settings, shown, CONFIRM)
    assert counts(db) == before
    assert decision_of(db, doc, GROSS) is None


def _hold_lock(database_url: str, doc: str, ready: threading.Event, release: threading.Event,
               before_commit=None) -> None:  # type: ignore[no-untyped-def]
    with psycopg.connect(database_url, autocommit=True) as other, other.transaction():
        stages.lock(other, doc, Stage.CHECKS)
        if before_commit is not None:
            before_commit(other)
        ready.set()
        release.wait(5)


def test_decide_waits_for_the_stage_lock(db, settings, docs, database_url) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    ready, release = threading.Event(), threading.Event()
    holder = threading.Thread(target=_hold_lock, args=(database_url, doc, ready, release))
    holder.start()
    assert ready.wait(5)
    threading.Timer(0.5, release.set).start()
    started = time.monotonic()
    with psycopg.connect(database_url, autocommit=True) as conn:
        decide(conn, settings, shown, CONFIRM)
    assert time.monotonic() - started >= 0.4
    holder.join(5)
    assert status_of(db, doc, GROSS)[0] == "accepted"


def test_check_reads_decisions_after_the_lock(db, settings, docs, database_url) -> None:  # type: ignore[no-untyped-def]
    # analyze U1: a `check` started while a decision is being stored must see it
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)

    def store(other: psycopg.Connection) -> None:
        store_decision(other, doc, GROSS, CONFIRM, shown.system_result,
                       shown.system_normalized, None)

    ready, release = threading.Event(), threading.Event()
    holder = threading.Thread(target=_hold_lock, args=(database_url, doc, ready, release, store))
    holder.start()
    assert ready.wait(5)
    threading.Timer(0.5, release.set).start()
    with psycopg.connect(database_url, autocommit=True) as conn:
        checks.run_checks(conn, settings, [doc], all_=False, again=True)
    holder.join(5)
    status, _, flags = status_of(db, doc, GROSS)
    assert (status, "human_confirmed" in flags) == ("accepted", True)


def test_stale_checks_refuse(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    db.execute("UPDATE document_text SET text_sha256 = %s WHERE document_id = %s",
               ("0" * 64, doc))
    with pytest.raises(UserError) as exc:
        decide(db, settings, shown, CONFIRM)
    assert "устарели" in str(exc.value)
    assert decision_of(db, doc, GROSS) is None
    with pytest.raises(UserError):
        current(db, settings, doc, GROSS)


def test_deleted_document(cli, db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    assert cli("remove", doc, "--yes").exit_code == 0
    with pytest.raises(DocreaderError) as exc:
        decide(db, settings, shown, CONFIRM)
    assert "не найден" in str(exc.value)


def test_unknown_field(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(UserError):
        current(db, settings, docs["check-vat"], "price")


def test_undo(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    rules_status = status_of(db, doc, GROSS)
    decided = decide(db, settings, current(db, settings, doc, GROSS), CONFIRM)
    result = undo(db, settings, doc, GROSS, decided)
    assert result == UndoResult(doc, GROSS, True, "needs_review")
    assert decision_of(db, doc, GROSS) is None
    assert status_of(db, doc, GROSS) == rules_status
    again = undo(db, settings, doc, GROSS, None)
    assert again == UndoResult(doc, GROSS, False, "needs_review")


def test_undo_conflict_and_without_comparison(db, settings, docs) -> None:  # type: ignore[no-untyped-def]
    doc = docs["check-vat"]
    shown = current(db, settings, doc, GROSS)
    decided = decide(db, settings, shown, CONFIRM)
    with pytest.raises(Conflict):
        undo(db, settings, doc, GROSS, shown)  # shown before the decision
    assert decision_of(db, doc, GROSS) is not None
    assert undo(db, settings, doc, GROSS, None).had_decision is True
    assert decided != current(db, settings, doc, GROSS)
