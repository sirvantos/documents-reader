"""Output of `docreader extract` with the group «Сроки и гарантия» (feature 18, T011).

Unit level: the header, `--json` and `ExtractRun.group_prompt_versions`, without a database.
The tests of features 16 and 17 build their runs without the terms version and stay as they are.
"""

from docreader.extraction import ExtractedDocument, ExtractRun
from docreader.render import render_extract_text


def _doc(**overrides: object) -> ExtractedDocument:
    base: dict[str, object] = {
        "document_id": "D-0001",
        "state": "done",
        "reason": None,
        "found": 16,
        "not_found": 0,
        "rejected": 0,
        "not_found_fields": [],
        "rejected_fields": [],
        "seconds": 1.0,
    }
    base.update(overrides)
    return ExtractedDocument(**base)  # type: ignore[arg-type]


def _run() -> ExtractRun:
    return ExtractRun(
        run_id=71,
        model="qwen3.6-27b-4bit",
        prompt_version="05.1",
        group_prompt_versions={"vat": "16.1", "payment": "17.1", "terms": "18.1"},
        documents=[_doc()],
    )


def test_details_line_names_all_four_prompts() -> None:
    last = render_extract_text(_run()).splitlines()[-1]
    assert last.endswith(
        "(запуск 71, модель qwen3.6-27b-4bit, "
        "подсказка 05.1, подсказка НДС 16.1, подсказка оплаты 17.1, "
        "подсказка сроков и гарантии 18.1)"
    )


def test_json_has_the_new_key_and_keeps_the_old_ones() -> None:
    data = _run().to_json()
    assert data["prompt_version"] == "05.1"
    assert data["vat_prompt_version"] == "16.1"
    assert data["payment_prompt_version"] == "17.1"
    assert data["terms_prompt_version"] == "18.1"


def test_group_prompt_versions_are_keyed_by_group_keys() -> None:
    assert _run().group_prompt_versions == {
        "vat": "16.1", "payment": "17.1", "terms": "18.1",
    }


def test_run_without_terms_version_keeps_the_old_header() -> None:
    run = _run()
    run.group_prompt_versions = {"vat": "16.1", "payment": "17.1"}
    last = render_extract_text(run).splitlines()[-1]
    assert last.endswith("подсказка оплаты 17.1)")
    assert "сроков и гарантии" not in last


def test_terms_fields_are_named_by_label_and_counted() -> None:
    doc = _doc(
        found=13,
        not_found=2,
        not_found_fields=["work_end_date", "performance_security_amount"],
        rejected=1,
        rejected_fields=["warranty_works_months"],
        state="needs_review",
        reason="Сроки и гарантия: отклонено: гарантия на работы, месяцев — "
        "значение не подтверждено цитатой",
    )
    run = _run()
    run.documents = [doc]
    lines = render_extract_text(run).splitlines()
    assert "полей найдено 13, не найдено 2, отклонено 1" in lines[-1]
    assert "срок окончания работ" in lines[0]
    assert "обеспечение исполнения" in lines[0]
    assert "гарантия на работы, месяцев" in lines[0]
    for name in ("work_end_date", "performance_security_amount", "warranty_works_months"):
        assert name not in lines[0]
