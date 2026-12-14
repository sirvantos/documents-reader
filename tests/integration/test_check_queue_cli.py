"""`check summary` and `check queue` on the synthetic contracts (feature 06, T015).

`check summary --json`: {"checks_version", "documents", "stale", "fields": {field: {status: n}},
"total": {status: n}, "decisions": {"confirm", "correct", "absent"}, "system_changed"}.
`check queue --json`: {"path" (relative to the data dir), "cards", "by_status": {status: n},
"by_field": {field: n}, "system_changed", "stale"}; the folder `checks/queue-<build>/` holds
`cards.json` (contracts/files.md), `index.html` and `img/`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.check_guard import assert_check_output_clean
from tests.integration.check_fixtures import add_check_contracts, check_model

STATUSES = ("accepted", "needs_review", "rejected", "not_found")


@pytest.fixture
def checked(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    ids = add_check_contracts(cli, tmp_path / "in")
    for name, doc in ids.items():
        use_model(check_model(name))
        assert cli("extract", doc).exit_code == 0
    assert cli("check").exit_code == 0
    return ids


def _json(cli, *args: str) -> dict:  # type: ignore[no-untyped-def]
    result = cli("check", *args, "--json")
    assert result.exit_code == 0, result.stderr
    return json.loads(result.stdout)


# --- summary --------------------------------------------------------------------------------


def test_summary_counts_per_field_and_total(cli, db, checked) -> None:  # type: ignore[no-untyped-def]
    report = _json(cli, "summary")
    assert report["documents"] == 9 and report["stale"] == 0
    assert sum(report["total"].values()) == 117  # thirteen fields since feature 17
    assert report["total"]["needs_review"] == 10  # the EXPECTED table of test_check_cli
    assert report["fields"]["currency"]["accepted"] == 9
    assert report["fields"]["amount_with_vat"]["needs_review"] == 4
    assert report["fields"]["contract_end_date"] == {
        "accepted": 8, "needs_review": 1, "rejected": 0, "not_found": 0,
    }
    assert report["decisions"] == {"confirm": 0, "correct": 0, "absent": 0}
    assert report["system_changed"] == 0


def test_summary_counts_stale_documents_and_leaves_their_statuses_out(
    cli, db, checked, use_model
) -> None:  # type: ignore[no-untyped-def]
    use_model(check_model("check-words"))
    assert cli("extract", checked["check-words"]).exit_code == 0
    report = _json(cli, "summary")
    assert report["stale"] == 1 and report["documents"] == 9
    assert sum(report["total"].values()) == 104  # eight documents, thirteen fields


def test_summary_text_is_clean(cli, db, checked) -> None:  # type: ignore[no-untyped-def]
    result = cli("check", "summary")
    assert result.exit_code == 0, result.stderr
    assert "Статусы полей (правила 17.1)" in result.stdout
    assert "всего" in result.stdout
    assert_check_output_clean(db, result.stdout + result.stderr)


# --- queue ----------------------------------------------------------------------------------


def _folder(data_dir: Path, report: dict) -> Path:  # type: ignore[type-arg]
    page = data_dir / report["path"]
    assert page.name == "index.html"
    return page.parent


def test_queue_page_and_cards(cli, db, data_dir, checked) -> None:  # type: ignore[no-untyped-def]
    report = _json(cli, "queue")
    folder = _folder(data_dir, report)
    assert folder.parent == data_dir / "checks" and folder.name.startswith("queue-")
    assert report["cards"] == 10 and report["by_status"]["needs_review"] == 10
    cards = json.loads((folder / "cards.json").read_text(encoding="utf-8"))
    assert cards["format"] == "docreader-check-cards/1" and cards["checks_version"] == "17.1"
    keys = [c["key"] for c in cards["cards"]]
    assert len(keys) == 10 and len(set(keys)) == 10
    # required fields first, the end date last (research R-9)
    assert cards["cards"][-1]["field"] == "contract_end_date"
    first = next(c for c in cards["cards"] if c["document_id"] == checked["check-words"])
    assert first["reasons"] == ["amount_words:words_differ"]
    assert first["system"]["result"] == "found" and first["system"]["quote"]
    assert (folder / "img").is_dir()


def test_queue_page_has_no_external_references(cli, data_dir, checked) -> None:  # type: ignore[no-untyped-def]
    html = (_folder(data_dir, _json(cli, "queue")) / "index.html").read_text(encoding="utf-8")
    assert "docreader-check-review/1" in html
    for ref in ("http:", "https:", "@import", "<link", 'src="//', "src='//"):
        assert ref not in html


def test_queue_of_named_documents(cli, data_dir, checked) -> None:  # type: ignore[no-untyped-def]
    report = _json(cli, "queue", checked["check-vat"])
    assert report["cards"] == 2
    assert report["by_field"] == {"amount_without_vat": 1, "amount_with_vat": 1}


def test_queue_with_no_cards_writes_an_empty_page(cli, data_dir, checked) -> None:  # type: ignore[no-untyped-def]
    # The working set may give no cards at all (quickstart Б1: 336 of 336 accepted).
    report = _json(cli, "queue", checked["check-clean"])
    assert report["cards"] == 0
    folder = _folder(data_dir, report)
    cards = json.loads((folder / "cards.json").read_text(encoding="utf-8"))
    assert cards["cards"] == []
    assert (folder / "index.html").is_file()
    text = cli("check", "queue", checked["check-clean"])
    assert text.exit_code == 0, text.stderr
    assert "карточек 0" in text.stdout


def test_queue_names_stale_documents_and_leaves_them_out(
    cli, data_dir, checked, use_model
) -> None:  # type: ignore[no-untyped-def]
    use_model(check_model("check-vat"))
    assert cli("extract", checked["check-vat"]).exit_code == 0
    report = _json(cli, "queue")
    assert report["stale"] == 1 and report["cards"] == 8


def test_queue_out_outside_the_data_dir_is_refused(cli, tmp_path, checked) -> None:  # type: ignore[no-untyped-def]
    result = cli("check", "queue", "--out", tmp_path / "elsewhere")
    assert result.exit_code == 1
    assert not (tmp_path / "elsewhere").exists()


def test_queue_text_is_clean(cli, db, checked) -> None:  # type: ignore[no-untyped-def]
    result = cli("check", "queue")
    assert result.exit_code == 0, result.stderr
    assert "Очередь: checks/queue-" in result.stdout
    assert_check_output_clean(db, result.stdout + result.stderr)


# --- queue_cards: the queue for the screen (feature 12e, T012; research R-8) ----------------


def _settings():  # type: ignore[no-untyped-def]
    from docreader.config import load_settings

    return load_settings()


def _page_cards(data_dir: Path, report: dict) -> list[dict]:
    folder = _folder(data_dir, report)
    return json.loads((folder / "cards.json").read_text(encoding="utf-8"))["cards"]


def _without_image(card: dict) -> dict:
    return {**card, "system": {**card["system"], "image": None}}


def test_queue_cards_are_the_cards_of_the_page(cli, db, data_dir, checked) -> None:  # type: ignore[no-untyped-def]
    from docreader.check_queue import queue_cards

    before = sorted(p.relative_to(data_dir) for p in data_dir.rglob("*"))
    cards = queue_cards(db, _settings())
    assert sorted(p.relative_to(data_dir) for p in data_dir.rglob("*")) == before  # no file
    page = _page_cards(data_dir, _json(cli, "queue"))
    assert [c["key"] for c in cards] == [c["key"] for c in page]
    extra = ("quote_start", "quote_end", "text_sha256")
    for card, on_page in zip(cards, page, strict=True):
        assert {k: v for k, v in card.items() if k not in extra} == _without_image(on_page)
        assert card["system"]["image"] is None
        if card["system"]["result"] == "found":
            start, end = card["quote_start"], card["quote_end"]
            assert isinstance(start, int) and isinstance(end, int) and start < end
            text_sha = db.execute(
                "SELECT text_sha256 FROM document_text WHERE document_id = %s",
                (card["document_id"],),
            ).fetchone()[0]
            assert card["text_sha256"] == text_sha
        else:
            assert (card["quote_start"], card["quote_end"]) == (None, None)


def test_queue_cards_leave_stale_documents_out(cli, db, checked) -> None:  # type: ignore[no-untyped-def]
    from docreader.check_queue import queue_cards

    doc = checked["check-words"]
    db.execute("UPDATE document_text SET text_sha256 = %s WHERE document_id = %s",
               ("0" * 64, doc))
    cards = queue_cards(db, _settings())
    assert cards and all(c["document_id"] != doc for c in cards)


def test_queue_cards_without_decided_with_system_changed(cli, db, data_dir, checked) -> None:  # type: ignore[no-untyped-def]
    from docreader import decisions
    from docreader.check_queue import queue_cards
    from docreader.checks import DecisionKind

    settings = _settings()
    first = queue_cards(db, settings)[0]
    doc, field = first["document_id"], first["field"]
    confirm = decisions.Decision(DecisionKind.ABSENT, None, None, None)
    decisions.decide(db, settings, decisions.current(db, settings, doc, field), confirm)
    keys = [c["key"] for c in queue_cards(db, settings)]
    assert first["key"] not in keys
    assert first["key"] not in [c["key"] for c in _page_cards(data_dir, _json(cli, "queue"))]
    # the system value changes under the decision: the field is back, with system_changed
    db.execute(
        "UPDATE field_decision SET system_normalized = 'другое', system_result = 'found'"
        " WHERE document_id = %s AND field = %s", (doc, field),
    )
    assert cli("check", doc, "--again").exit_code == 0
    back = {c["key"]: c for c in queue_cards(db, settings)}
    assert first["key"] in back
    assert "system_changed" in back[first["key"]]["flags"]
    assert back[first["key"]]["decision"]["kind"] == "absent"
