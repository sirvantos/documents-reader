"""Which card of the queue opens next (feature 12e, T014; data-model.md «Очередь на экране»)."""

from __future__ import annotations

from docreader.screen import next_card

KEYS = ("D-0001/a", "D-0001/b", "D-0002/a", "D-0003/c")


def test_first_card_when_nothing_is_open() -> None:
    assert next_card(KEYS, None, frozenset()) == "D-0001/a"


def test_the_card_after_the_current_one() -> None:
    assert next_card(KEYS, "D-0001/b", frozenset()) == "D-0002/a"


def test_skipped_cards_are_passed_over() -> None:
    assert next_card(KEYS, "D-0001/a", frozenset({"D-0001/b", "D-0002/a"})) == "D-0003/c"


def test_wraps_to_the_start() -> None:
    assert next_card(KEYS, "D-0003/c", frozenset()) == "D-0001/a"
    assert next_card(KEYS, "D-0002/a", frozenset({"D-0003/c"})) == "D-0001/a"


def test_current_no_longer_in_the_queue() -> None:
    # decided: the next one in the queue's order after where it stood is not known; the
    # first card not skipped opens
    assert next_card(("D-0001/a", "D-0002/a"), "D-0001/b", frozenset()) == "D-0001/a"


def test_none_when_all_are_skipped_or_none_left() -> None:
    assert next_card(KEYS, "D-0001/a", frozenset(KEYS)) is None
    assert next_card((), None, frozenset()) is None
    assert next_card((), "D-0001/a", frozenset()) is None


def test_the_only_card_not_skipped_is_the_current_one() -> None:
    assert next_card(KEYS, "D-0001/a", frozenset(KEYS) - {"D-0001/a"}) == "D-0001/a"
