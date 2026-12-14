"""The write of the prototype and of the field groups (feature 17, T011; research R-1,
data-model «Допустимые наборы записи», «Состояние стадии `extraction`»).

`store_groups` takes the prototype whole and/or any group whole, one result per field, and
replaces only those rows; the stage state is the worst of the parts, the stored parts of the
prototype and of the other groups stay. No model here: the results are built by hand.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations

import psycopg
import pytest

from docreader import extraction, runs, verify
from docreader.extraction import PROTOTYPE_PART, store_document, store_groups
from docreader.extraction_groups import PAYMENT, VAT
from docreader.fields import EXTRACTED_NAMES, FIELD_NAMES, Result
from docreader.stages import RunStage, State
from docreader.verify import FieldResult
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import add_variants, field_rows, text_sha
from tests.integration.test_extract_vat_group import BASE_GROUP, add_vat
from tests.integration.test_extract_vat_group import extract as vat_extract
from tests.integration.test_read import stage

PAYMENT_NAMES = tuple(f.name for f in PAYMENT.fields)
VAT_GROUP = tuple(f.name for f in VAT.fields)
DONE = (State.DONE, None)


def _found(name: str, value: str = "v") -> FieldResult:
    return FieldResult(
        name, Result.FOUND, value_text=value, value_normalized=value, quote=f"цитата {value}",
        quote_start=0, quote_end=5, clause_key="преамбула", page=1, pages=(1,),
        proposed_value=value, proposed_clause="преамбула",
    )


def _all(names: Sequence[str], value: str = "v") -> list[FieldResult]:
    return [_found(name, value) for name in names]


def _failed(names: Sequence[str], reason: str = "не по форме") -> list[FieldResult]:
    return [FieldResult(name, Result.FAILED, reason=reason) for name in names]


@pytest.fixture
def doc(cli, tmp_path) -> str:
    return add_variants(cli, tmp_path / "in", "base")[0]


def _run(db) -> int:
    return runs.start_run(db, RunStage.EXTRACTION, {})


def _write_all(db, doc: str, value: str = "old") -> int:
    run_id = _run(db)
    store_document(db, doc, _all(EXTRACTED_NAMES, value), State.DONE, None, run_id,
                   text_sha(db, doc))
    return run_id


def _values(db, doc: str) -> dict[str, str]:
    return {n: r["value_text"] for n, r in field_rows(db, doc, EXTRACTED_NAMES).items()}


def _set_stage(db, doc: str, state: str, reason: str | None) -> None:
    db.execute(
        "UPDATE stage_status SET state = %s, reason = %s"
        " WHERE document_id = %s AND stage = 'extraction'", (state, reason, doc),
    )


# --- the allowed sets ----------------------------------------------------------------------

PARTS = {PROTOTYPE_PART: FIELD_NAMES, "vat": VAT_GROUP, "payment": PAYMENT_NAMES}
SETS = [c for n in (1, 2, 3) for c in combinations(PARTS, n)]


@pytest.mark.parametrize("parts", SETS, ids=["+".join(p) for p in SETS])
def test_every_union_of_whole_parts_is_written(db, doc, parts) -> None:
    _write_all(db, doc)
    names = [n for p in parts for n in PARTS[p]]
    states = {p: DONE for p in parts if p != PROTOTYPE_PART}
    prototype = DONE if PROTOTYPE_PART in parts else None
    run_id = _run(db)
    assert store_groups(
        db, doc, _all(names, "new"), states, run_id, text_sha(db, doc), prototype_state=prototype
    ) == DONE
    assert _values(db, doc) == {n: ("new" if n in names else "old") for n in EXTRACTED_NAMES}
    assert stage(db, doc, "extraction") == ("done", None, run_id)


@pytest.mark.parametrize(
    ("results", "states"),
    [
        (_all(PAYMENT_NAMES[:3]), {"payment": DONE}),  # a group field missing
        ([*_all(PAYMENT_NAMES), _found("payment_days")], {"payment": DONE}),  # twice
        ([*_all(PAYMENT_NAMES[:3]), _found("vat_rate")], {"payment": DONE}),  # mixed
        (_all(PAYMENT_NAMES), {"vat": DONE}),  # results of another part than the states
        (_all(PAYMENT_NAMES), {"payment": DONE, "vat": DONE}),  # a state without rows
        (_all(PAYMENT_NAMES), {"другое": DONE}),  # an unknown group
        ([], {}),  # nothing
    ],
)
def test_a_set_not_made_of_whole_parts_is_refused_before_the_write(
    db, doc, results, states
) -> None:
    first = _write_all(db, doc)
    with pytest.raises(ValueError):
        store_groups(db, doc, results, states, _run(db), text_sha(db, doc))
    assert set(_values(db, doc).values()) == {"old"}
    assert stage(db, doc, "extraction") == ("done", None, first)


def test_prototype_rows_without_the_prototype_state_are_refused(db, doc) -> None:
    _write_all(db, doc)
    with pytest.raises(ValueError):
        store_groups(db, doc, _all(FIELD_NAMES), {}, _run(db), text_sha(db, doc))
    assert set(_values(db, doc).values()) == {"old"}


@pytest.mark.parametrize(
    "names", [EXTRACTED_NAMES, FIELD_NAMES + VAT_GROUP, VAT_GROUP + PAYMENT_NAMES]
)
def test_store_document_takes_any_union_of_whole_parts(db, doc, names) -> None:
    run_id = _run(db)
    store_document(db, doc, _failed(names), State.FAILED, "x", run_id, text_sha(db, doc))
    assert {r["result"] for r in field_rows(db, doc, names).values()} == {"failed"}
    assert stage(db, doc, "extraction") == ("failed", "x", run_id)


# --- the state -------------------------------------------------------------------------------


def test_group_write_keeps_the_prototype_and_other_group_parts(db, doc) -> None:
    _write_all(db, doc)
    _set_stage(
        db, doc, "needs_review",
        "причина прототипа; НДС и валюта: причина НДС; Оплата: старая причина",
    )
    state = store_groups(
        db, doc, _all(PAYMENT_NAMES, "new"), {"payment": (State.NEEDS_REVIEW, "новая")},
        _run(db), text_sha(db, doc),
    )
    expected = "причина прототипа; НДС и валюта: причина НДС; Оплата: новая"
    assert state == (State.NEEDS_REVIEW, expected)
    assert stage(db, doc, "extraction")[:2] == ("needs_review", expected)


def test_a_failed_prototype_stays_failed_after_a_group_success(db, doc) -> None:
    run_id = _run(db)
    results = [*_failed(FIELD_NAMES), *_all(VAT_GROUP), *_all(PAYMENT_NAMES)]
    store_document(db, doc, results, State.FAILED, "не по форме", run_id, text_sha(db, doc))
    state = store_groups(db, doc, _all(PAYMENT_NAMES, "new"), {"payment": DONE}, _run(db),
                         text_sha(db, doc))
    assert state == (State.FAILED, "не по форме")
    assert stage(db, doc, "extraction")[:2] == ("failed", "не по форме")


def test_the_groups_own_failure_is_cleared_by_its_success(db, doc) -> None:
    run_id = _run(db)
    results = [*_all(FIELD_NAMES), *_all(VAT_GROUP), *_failed(PAYMENT_NAMES)]
    store_document(db, doc, results, State.FAILED, "Оплата: не по форме", run_id,
                   text_sha(db, doc))
    state = store_groups(db, doc, _all(PAYMENT_NAMES, "new"), {"payment": DONE}, _run(db),
                         text_sha(db, doc))
    assert state == DONE
    assert {r["result"] for r in field_rows(db, doc, PAYMENT_NAMES).values()} == {"found"}


def test_another_groups_failure_stays(db, doc) -> None:
    run_id = _run(db)
    results = [*_all(FIELD_NAMES), *_failed(VAT_GROUP), *_all(PAYMENT_NAMES)]
    store_document(db, doc, results, State.FAILED, "НДС и валюта: не по форме", run_id,
                   text_sha(db, doc))
    assert store_groups(
        db, doc, _all(PAYMENT_NAMES, "new"), {"payment": DONE}, _run(db), text_sha(db, doc)
    ) == (State.FAILED, "НДС и валюта: не по форме")


def test_payment_not_found_does_not_worsen_the_state(db, doc) -> None:
    _write_all(db, doc)
    not_found = [FieldResult(n, Result.NOT_FOUND) for n in PAYMENT_NAMES]
    assert store_groups(
        db, doc, not_found, {"payment": DONE}, _run(db), text_sha(db, doc)
    ) == DONE
    assert {r["result"] for r in field_rows(db, doc, PAYMENT_NAMES).values()} == {"not_found"}


def test_a_stage_only_failure_stays_beside_an_old_failed_group(db, doc) -> None:
    # the last resort of a failed document sets only the stage state (feature 15, F-037);
    # an older failed row of «НДС и валюта» must not make it look explained
    run_id = _run(db)
    results = [*_all(FIELD_NAMES), *_failed(VAT_GROUP), *_all(PAYMENT_NAMES)]
    store_document(db, doc, results, State.FAILED, "НДС и валюта: не по форме", run_id,
                   text_sha(db, doc))
    stored = "ошибка извлечения: ValueError; запись результатов не удалась: RuntimeError"
    _set_stage(db, doc, "failed", stored)
    state = store_groups(db, doc, _all(PAYMENT_NAMES, "new"), {"payment": DONE}, _run(db),
                         text_sha(db, doc))
    assert state == (State.FAILED, stored)
    # the old failed group itself succeeds now: the stage-only failure still stays
    state = store_groups(db, doc, _all(VAT_GROUP, "new"), {"vat": DONE}, _run(db),
                         text_sha(db, doc))
    assert state == (State.FAILED, stored)
    assert stage(db, doc, "extraction")[:2] == ("failed", stored)


def test_a_failed_backfill_is_the_groups_part_and_a_later_backfill_clears_it(
    cli, db, tmp_path, use_model, monkeypatch: pytest.MonkeyPatch
) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    vat_extract(cli, use_model, doc, BASE_GROUP)
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(VAT_GROUP)),
    )
    _set_stage(db, doc, "needs_review", "причина прототипа")

    def boom(spec, answer_, index):
        raise ValueError("first")

    with monkeypatch.context() as patch:
        patch.setattr(verify, "check_field", boom)
        model = use_model(ScriptedModel(vat=(BASE_GROUP,)))
        assert cli("extract").exit_code == 0
    assert model.requests == []  # the backfill: no prototype request
    assert {r["result"] for r in field_rows(db, doc, VAT_GROUP).values()} == {"failed"}
    assert stage(db, doc, "extraction")[:2] == (
        "failed", "причина прототипа; НДС и валюта: ошибка извлечения: ValueError"
    )

    use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    assert cli("extract").exit_code == 0
    assert {r["result"] for r in field_rows(db, doc, VAT_GROUP).values()} == {"found"}
    assert stage(db, doc, "extraction")[:2] == ("needs_review", "причина прототипа")


def test_a_failed_write_of_a_failed_backfill_keeps_the_other_parts(
    cli, db, tmp_path, use_model, monkeypatch: pytest.MonkeyPatch
) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    vat_extract(cli, use_model, doc, BASE_GROUP)
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(VAT_GROUP)),
    )
    _set_stage(db, doc, "needs_review", "причина прототипа")

    def boom(spec, answer_, index):
        raise ValueError("first")

    def no_write(*args, **kwargs):
        raise RuntimeError("write")

    with monkeypatch.context() as patch:
        patch.setattr(verify, "check_field", boom)
        patch.setattr(extraction, "store_groups", no_write)
        use_model(ScriptedModel(vat=(BASE_GROUP,)))
        assert cli("extract").exit_code == 0
    assert stage(db, doc, "extraction")[:2] == (
        "failed",
        "причина прототипа; НДС и валюта: ошибка извлечения: ValueError;"
        " НДС и валюта: запись результатов не удалась: RuntimeError",
    )

    model = use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    assert cli("extract").exit_code == 0
    assert model.requests == []  # the prototype is not taken as failed
    assert stage(db, doc, "extraction")[:2] == ("needs_review", "причина прототипа")


def test_a_refused_row_rolls_the_group_write_back(db, doc) -> None:
    first = _write_all(db, doc)
    bad = _all(PAYMENT_NAMES, "new")
    bad[1] = FieldResult("payment_day_kind", Result.FOUND, value_text="x")  # no quote
    with pytest.raises(psycopg.errors.CheckViolation):
        store_groups(db, doc, bad, {"payment": (State.NEEDS_REVIEW, "x")}, _run(db),
                     text_sha(db, doc))
    assert set(_values(db, doc).values()) == {"old"}
    assert stage(db, doc, "extraction") == ("done", None, first)
