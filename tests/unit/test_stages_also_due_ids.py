"""`select_parsed_documents(also_due_ids=…)` (feature 17, T018, research R-1).

The groups give the backfill as a set of ids, not one constant query: `also_due_ids` adds
them to the documents due by state; availability, `only`, the order by number and the
explicit selections work as before. A fake connection answers the two queries the function
runs, so no database is needed.
"""

from __future__ import annotations

from typing import Any

import pytest

from docreader.stages import Stage, State, select_parsed_documents

# id, seq, structure state, has clauses, stale, no text
_PARSED = (State.DONE, True, False, False)
_ROWS = [
    ("D-0001", 1, *_PARSED),
    ("D-0002", 2, *_PARSED),
    ("D-0003", 3, State.PENDING, False, False, False),  # not parsed
    ("D-0004", 4, *_PARSED),
]


class _Result:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows

    def __iter__(self):
        return iter(self._rows)


class _Conn:
    """Answers the status query and the query of due states; records the other queries."""

    def __init__(self, due_by_state: set[str], also: set[str] | None = None) -> None:
        self.due_by_state = due_by_state
        self.also = also or set()
        self.queries: list[str] = []

    def execute(self, query: str, params: Any = None) -> _Result:
        self.queries.append(query)
        if "FROM document d" in query:
            return _Result(list(_ROWS))
        if query.startswith("SELECT document_id FROM stage_status"):
            return _Result([(doc,) for doc in sorted(self.due_by_state)])
        return _Result([(doc,) for doc in sorted(self.also)])


def _select(conn: _Conn, *args: Any, **kwargs: Any) -> tuple[list[str], list]:
    return select_parsed_documents(conn, *args, stage=Stage.EXTRACTION, **kwargs)  # type: ignore[arg-type]  # the fake connection


def test_without_ids_only_the_states_count() -> None:
    assert _select(_Conn({"D-0002"}), None, False) == (["D-0002"], [])


def test_ids_add_to_the_documents_due_by_state_in_number_order() -> None:
    chosen = _select(_Conn({"D-0002"}), None, False, also_due_ids={"D-0004", "D-0001"})
    assert chosen == (["D-0001", "D-0002", "D-0004"], [])


def test_ids_of_unavailable_documents_are_not_taken() -> None:
    assert _select(_Conn(set()), None, False, also_due_ids={"D-0003", "D-0009"}) == ([], [])


def test_only_narrows_the_ids() -> None:
    chosen = _select(
        _Conn(set()), None, False, ["D-0004"], also_due_ids={"D-0001", "D-0004"}
    )
    assert chosen == (["D-0004"], [])


def test_empty_ids_add_nothing() -> None:
    assert _select(_Conn({"D-0001"}), None, False, also_due_ids=set()) == (["D-0001"], [])


def test_ids_and_query_together() -> None:
    conn = _Conn(set(), also={"D-0002"})
    chosen = _select(conn, None, False, also_due="SELECT 'q'", also_due_ids={"D-0004"})
    assert chosen == (["D-0002", "D-0004"], [])


@pytest.mark.parametrize(("seqs", "all_documents"), [([2], False), (None, True)])
def test_explicit_selection_ignores_the_ids(seqs, all_documents: bool) -> None:
    chosen, _ = _select(_Conn(set()), seqs, all_documents, also_due_ids={"D-0004"})
    assert chosen == (["D-0002"] if seqs else ["D-0001", "D-0002", "D-0004"])


def test_ids_run_no_query() -> None:
    conn = _Conn(set())
    _select(conn, None, False, also_due_ids={"D-0001"})
    assert len(conn.queries) == 2  # the status query and the query of due states
