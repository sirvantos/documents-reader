"""The state of the extraction stage built from its parts (feature 17, T011; research R-1,
data-model «Состояние стадии `extraction`»).

`stage_state` is pure: the stored state and reason, the parts whose rows hold a `failed`
result, and the new parts of this write. The part of the prototype has no prefix; the part
of a group starts with «<title>: », each of its reason parts.
"""

from __future__ import annotations

import pytest

from docreader.extraction import PROTOTYPE_PART, stage_state
from docreader.stages import State

DONE = (State.DONE, None)


def test_worst_of_the_new_parts_wins_and_reasons_are_joined_in_part_order() -> None:
    state, reason = stage_state(
        State.PENDING, None, set(),
        {
            "payment": (State.FAILED, "ответ модели не по форме после 2 повторов"),
            PROTOTYPE_PART: (State.NEEDS_REVIEW, "отклонено: номер договора — x"),
            "vat": (State.NEEDS_REVIEW, "отклонено: ставка НДС — y"),
        },
    )
    assert state is State.FAILED
    assert reason == (
        "отклонено: номер договора — x; НДС и валюта: отклонено: ставка НДС — y;"
        " Оплата: ответ модели не по форме после 2 повторов"
    )


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        ((DONE, DONE, DONE), State.DONE),
        ((DONE, (State.NEEDS_REVIEW, "a"), DONE), State.NEEDS_REVIEW),
        (((State.NEEDS_REVIEW, "a"), DONE, (State.FAILED, "b")), State.FAILED),
        (((State.FAILED, "a"), (State.NEEDS_REVIEW, "b"), DONE), State.FAILED),
    ],
)
def test_failed_beats_needs_review_beats_done(parts, expected) -> None:
    new = dict(zip((PROTOTYPE_PART, "vat", "payment"), parts, strict=True))
    assert stage_state(State.PENDING, None, set(), new)[0] is expected


def test_all_parts_done_has_no_reason() -> None:
    assert stage_state(
        State.NEEDS_REVIEW, "старое", set(), {PROTOTYPE_PART: DONE, "vat": DONE, "payment": DONE}
    ) == DONE


def test_every_reason_part_of_a_group_gets_the_prefix() -> None:
    _, reason = stage_state(
        State.PENDING, None, set(),
        {"payment": (State.NEEDS_REVIEW, "отклонено: доля аванса — x; низкое качество: y")},
    )
    assert reason == "Оплата: отклонено: доля аванса — x; Оплата: низкое качество: y"


def test_a_group_write_replaces_only_its_own_reason_parts() -> None:
    stored = (
        "причина прототипа; НДС и валюта: отклонено: ставка НДС — x;"
        " Оплата: отклонено: доля аванса — y; Оплата: низкое качество: z"
    )
    state, reason = stage_state(
        State.NEEDS_REVIEW, stored, set(), {"payment": (State.NEEDS_REVIEW, "новое")}
    )
    assert state is State.NEEDS_REVIEW
    assert reason == "причина прототипа; НДС и валюта: отклонено: ставка НДС — x; Оплата: новое"


def test_a_group_done_drops_its_old_parts_and_keeps_the_others() -> None:
    stored = "НДС и валюта: отклонено: ставка НДС — x; Оплата: отклонено: доля аванса — y"
    assert stage_state(State.NEEDS_REVIEW, stored, set(), {"payment": DONE}) == (
        State.NEEDS_REVIEW, "НДС и валюта: отклонено: ставка НДС — x"
    )


def test_a_group_done_after_only_its_own_failure_is_done() -> None:
    stored = "Оплата: ответ модели не по форме после 2 повторов"
    assert stage_state(State.FAILED, stored, {"payment"}, {"payment": DONE}) == DONE


def test_a_failed_prototype_is_not_reset_by_a_group_success() -> None:
    stored = "ответ модели не по форме после 2 повторов; Оплата: x"
    state, reason = stage_state(State.FAILED, stored, {PROTOTYPE_PART}, {"payment": DONE})
    assert state is State.FAILED
    assert reason == "ответ модели не по форме после 2 повторов"


def test_a_failed_other_group_stays_failed() -> None:
    stored = "НДС и валюта: ответ модели не по форме после 2 повторов"
    assert stage_state(State.FAILED, stored, {"vat"}, {"payment": DONE}) == (
        State.FAILED, stored
    )


def test_a_kept_part_without_failed_rows_is_needs_review() -> None:
    # the stored state was failed because of the group written now; the rest is a review
    stored = "причина прототипа; Оплата: ответ модели не по форме после 2 повторов"
    assert stage_state(State.FAILED, stored, {"payment"}, {"payment": DONE}) == (
        State.NEEDS_REVIEW, "причина прототипа"
    )


def test_a_stored_failure_without_failed_rows_belongs_to_the_prototype() -> None:
    # the write of failed rows failed: only the stage state says so (feature 15, F-037)
    stored = "ошибка извлечения: ValueError; запись результатов не удалась: RuntimeError"
    assert stage_state(State.FAILED, stored, set(), {"vat": DONE}) == (State.FAILED, stored)


def test_a_stored_failure_not_explained_by_the_written_parts_stays() -> None:
    # an older failed group row elsewhere does not explain a stage-only failure
    stored = "ошибка извлечения: ValueError; запись результатов не удалась: RuntimeError"
    for written in ("vat", "payment"):
        assert stage_state(State.FAILED, stored, {"vat"}, {written: DONE}) == (
            State.FAILED, stored
        )


def test_the_prototype_part_is_replaced_when_the_prototype_is_written() -> None:
    stored = "старая причина прототипа; Оплата: отклонено: доля аванса — y"
    assert stage_state(
        State.FAILED, stored, {PROTOTYPE_PART}, {PROTOTYPE_PART: DONE, "vat": DONE}
    ) == (State.NEEDS_REVIEW, "Оплата: отклонено: доля аванса — y")


def test_nothing_new_and_nothing_stored_is_done() -> None:
    assert stage_state(State.PENDING, None, set(), {"vat": DONE}) == DONE


def test_an_unknown_part_is_refused() -> None:
    with pytest.raises(ValueError, match="неизвестная часть"):
        stage_state(State.PENDING, None, set(), {"другое": DONE})
