"""F-016 (feature 15): one result of a stage run for `parse`, `extract` and `index`.

`stages.StageRun` holds what the three results share (run number, documents, skipped,
interrupted); `stages.Stopped` is the one record of a stopped model server. The JSON of
each result stays letter for letter what it was before feature 15, keys in the same order:
the expected dicts below are that output. Written by the main session before the code
(test-first): the implementer must not change it.
"""

from __future__ import annotations

import json

from docreader import extraction, indexing, stages
from docreader.extraction import ExtractedDocument, ExtractRun
from docreader.indexing import IndexedDocument, IndexRun
from docreader.parsing import ParsedDocument, ParseRun
from docreader.stages import SkippedDocument, StageRun, State, Stopped

SKIPPED = SkippedDocument("D-0009", "не разобран — выполните docreader parse D-0009")


def _keys(obj: dict) -> list[str]:
    return list(obj)


def test_one_base_and_one_stopped_record() -> None:
    for run in (ExtractRun, IndexRun, ParseRun):
        assert issubclass(run, StageRun)
    assert extraction.Stopped is stages.Stopped
    assert indexing.Stopped is stages.Stopped


def test_extract_run_json_unchanged() -> None:
    run = ExtractRun(
        run_id=7,
        model="qwen",
        prompt_version="05.3",
        documents=[
            ExtractedDocument("D-0001", State.DONE, None, 5, 1, 0, ["price"], [], 1.5),
            ExtractedDocument("D-0002", State.NEEDS_REVIEW, "x", 3, 2, 1, ["a", "b"], ["c"], 2.0),
            ExtractedDocument("D-0003", State.FAILED, "ошибка", 0, 0, 0, [], [], None),
        ],
        skipped=[SKIPPED],
        stopped=Stopped("D-0004", "сервер не отвечает"),
    )
    got = run.to_json()
    assert _keys(got) == [
        "run_id", "model", "prompt_version", "vat_prompt_version", "payment_prompt_version",
        "terms_prompt_version", "documents", "skipped", "totals",
        "interrupted", "stopped",
    ]
    assert got["totals"] == {
        "extracted": 2, "needs_review": 1, "failed": 1, "skipped": 1,
        "fields_found": 8, "fields_not_found": 3, "fields_rejected": 1,
    }
    assert _keys(got["totals"]) == [
        "extracted", "needs_review", "failed", "skipped",
        "fields_found", "fields_not_found", "fields_rejected",
    ]
    assert got["documents"][1] == {
        "document_id": "D-0002", "state": "needs_review", "reason": "x", "found": 3,
        "not_found": 2, "rejected": 1, "not_found_fields": ["a", "b"],
        "rejected_fields": ["c"], "seconds": 2.0,
    }
    assert got["skipped"] == [{"document_id": "D-0009", "reason": SKIPPED.reason}]
    assert got["stopped"] == {"document_id": "D-0004", "reason": "сервер не отвечает"}
    assert got["interrupted"] is False
    assert run.totals == got["totals"]
    json.dumps(got, ensure_ascii=False)  # plain JSON values only


def test_index_run_json_unchanged() -> None:
    run = IndexRun(
        run_id=3,
        model="bge-m3",
        served_model="bge-m3-q8",
        dims=1024,
        documents=[
            IndexedDocument("D-0001", State.DONE, None, 4, 4, 4, 0, 0.5),
            IndexedDocument("D-0002", State.NEEDS_REVIEW, "нет отрывков", 0, 0, 0, 0, 0.1),
            IndexedDocument("D-0003", State.FAILED, "ошибка", 0, 0, 0, 0, 0.2),
        ],
        skipped=[SKIPPED],
        interrupted=True,
    )
    got = run.to_json()
    assert _keys(got) == [
        "run_id", "model", "served_model", "dims", "documents", "skipped", "totals",
        "interrupted", "stopped",
    ]
    assert got["totals"] == {
        "indexed": 1, "needs_review": 1, "failed": 1, "skipped": 1, "passages": 4,
    }
    assert _keys(got["totals"]) == ["indexed", "needs_review", "failed", "skipped", "passages"]
    assert got["stopped"] is None
    assert got["interrupted"] is True
    assert got["documents"][0] == {
        "document_id": "D-0001", "state": "done", "reason": None, "passages": 4,
        "word_entries": 4, "vectors": 4, "truncated": 0, "seconds": 0.5,
    }


def test_parse_run_json_unchanged() -> None:
    run = ParseRun(
        run_id=1,
        documents=[
            ParsedDocument("D-0001", State.DONE, None, 2, 10, 1, 3, True),
            ParsedDocument("D-0002", State.NEEDS_REVIEW, "x", 1, 0, None, None, False),
        ],
        skipped=[SKIPPED],
    )
    got = run.to_json()
    # `parse` never had a model, so it never had `stopped`
    assert _keys(got) == ["run_id", "documents", "skipped", "totals", "interrupted"]
    assert got["totals"] == {"parsed": 2, "needs_review": 1, "failed": 0, "skipped": 1}
    assert _keys(got["totals"]) == ["parsed", "needs_review", "failed", "skipped"]


def test_empty_runs() -> None:
    assert ExtractRun().to_json()["totals"]["extracted"] == 0
    assert IndexRun().to_json()["documents"] == []
    assert ParseRun().to_json() == {
        "run_id": None, "documents": [], "skipped": [],
        "totals": {"parsed": 0, "needs_review": 0, "failed": 0, "skipped": 0},
        "interrupted": False,
    }
