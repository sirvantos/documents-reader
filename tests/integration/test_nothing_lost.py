"""F-037 (feature 15, T073): a failed write of extraction results is not lost silently.

When a document's extraction fails and writing its failed results fails too, the stage reason
gets «; запись результатов не удалась: <Тип>» (the type only, never the message), and the
command's own output says the same. Written by the main session before the code (test-first):
the implementer must not change it.
"""

from __future__ import annotations

import pytest

from docreader import extraction, verify
from docreader.stages import State
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import add_variants, answer, missing_answer
from tests.integration.test_read import stage


def test_failed_write_of_failed_results_is_in_the_reason(
    cli, db, tmp_path, use_model, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = "МАРКЕР-ЗАПИСИ-5521"
    a, b = add_variants(cli, tmp_path / "in", "base", "missing")
    real_check, real_store = verify.check_field, extraction.store_document
    calls = {"n": 0}

    def boom(spec, answer_, index):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("first")
        return real_check(spec, answer_, index)

    def store(conn, doc_id, results, state, *rest):
        if state is State.FAILED:
            raise RuntimeError(marker)
        return real_store(conn, doc_id, results, state, *rest)

    monkeypatch.setattr(verify, "check_field", boom)
    monkeypatch.setattr(extraction, "store_document", store)
    use_model(ScriptedModel(answer(), missing_answer()))

    result = cli("extract", "--json")

    assert result.exit_code == 0, result.stderr
    reason = "ошибка извлечения: ValueError; запись результатов не удалась: RuntimeError"
    assert stage(db, a, "extraction")[:2] == ("failed", reason)
    assert reason in result.stdout
    assert stage(db, b, "extraction")[0] == "done"
    assert marker not in result.stdout + result.stderr
    assert marker not in str(stage(db, a, "extraction"))


def test_a_good_write_keeps_the_plain_reason(
    cli, db, tmp_path, use_model, monkeypatch: pytest.MonkeyPatch
) -> None:
    (a,) = add_variants(cli, tmp_path / "in", "base")

    def boom(spec, answer_, index):
        raise ValueError("first")

    monkeypatch.setattr(verify, "check_field", boom)
    use_model(ScriptedModel(answer()))
    assert cli("extract").exit_code == 0
    assert stage(db, a, "extraction")[:2] == ("failed", "ошибка извлечения: ValueError")
