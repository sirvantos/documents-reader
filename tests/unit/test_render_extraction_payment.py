"""Output of `docreader extract` with the group «Оплата» (feature 17, T012; contracts/cli.md).

Unit level: the header, `--json` and `ExtractRun.group_prompt_versions`, without a database.
`tests/unit/test_render_extraction.py` (feature 16) builds the run with `vat_prompt_version=…`
and stays as it is.
"""

from docreader.extraction import ExtractedDocument, ExtractRun
from docreader.render import render_extract_text


def _doc(**overrides: object) -> ExtractedDocument:
    base: dict[str, object] = {
        "document_id": "D-0001",
        "state": "done",
        "reason": None,
        "found": 13,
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
        run_id=61,
        model="qwen3.6-27b-4bit",
        prompt_version="05.1",
        group_prompt_versions={"vat": "16.1", "payment": "17.1"},
        documents=[_doc()],
    )


def test_details_line_names_all_three_prompts() -> None:
    last = render_extract_text(_run()).splitlines()[-1]
    assert last.endswith(
        "(запуск 61, модель qwen3.6-27b-4bit, "
        "подсказка 05.1, подсказка НДС 16.1, подсказка оплаты 17.1)"
    )


def test_json_has_the_three_prompt_versions() -> None:
    data = _run().to_json()
    assert data["prompt_version"] == "05.1"
    assert data["vat_prompt_version"] == "16.1"
    assert data["payment_prompt_version"] == "17.1"


def test_group_prompt_versions_are_keyed_by_group_keys() -> None:
    assert _run().group_prompt_versions == {"vat": "16.1", "payment": "17.1"}


def test_vat_prompt_version_argument_still_works() -> None:
    run = ExtractRun(run_id=1, model="m", prompt_version="05.1", vat_prompt_version="16.1")
    assert run.group_prompt_versions["vat"] == "16.1"
    assert run.to_json()["vat_prompt_version"] == "16.1"


def test_payment_fields_are_named_by_label_and_counted() -> None:
    doc = _doc(
        found=10,
        not_found=2,
        not_found_fields=["advance_share", "retention_share"],
        rejected=1,
        rejected_fields=["payment_days"],
        state="needs_review",
        reason="отклонено: срок оплаты — значение не подтверждено цитатой",
    )
    run = _run()
    run.documents = [doc]
    lines = render_extract_text(run).splitlines()
    assert "полей найдено 10, не найдено 2, отклонено 1" in lines[-1]
    assert "доля аванса" in lines[0]
    assert "гарантийное удержание" in lines[0]
    assert "срок оплаты, дней" in lines[0]
    assert "payment_days" not in lines[0] and "advance_share" not in lines[0]
