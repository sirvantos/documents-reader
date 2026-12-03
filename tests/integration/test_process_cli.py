"""`docreader process` through the CLI (feature 14, T009): text, JSON, repeat run, errors.

Synthetic contracts and fakes only (tests/integration/process_fixtures.py). The stdout
and stderr contract is specs/017-process-command/contracts/process-cli.md.
"""

from __future__ import annotations

import json

import pytest

from tests.integration.process_fixtures import install_fakes, make_folder


@pytest.fixture
def folder(cli, tmp_path, use_engine, use_model, use_embedder):
    """A new folder of two digital contracts and one scan, the fakes installed."""
    made = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    return made


def test_process_folder_prints_progress_and_summary(cli, folder) -> None:
    result = cli("process", str(folder))

    assert result.exit_code == 0
    assert result.stdout.startswith("Обработка:")
    for doc_id in ("D-0001", "D-0002", "D-0003"):
        assert any(line.startswith(doc_id) for line in result.stdout.splitlines()), doc_id
    assert "[1/6] Распознавание: " in result.stderr


def test_process_json_prints_events_and_ends_with_summary(cli, folder) -> None:
    result = cli("process", str(folder), "--json")

    assert result.exit_code == 0
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    events = [json.loads(line) for line in lines]
    assert all("event" in event for event in events)
    assert events[-1]["event"] == "summary"
    assert events[-1]["outcome"] == "done"


def test_second_process_run_has_nothing_to_do(cli, folder) -> None:
    first = cli("process", str(folder))
    assert first.exit_code == 0

    second = cli("process", str(folder))

    assert second.exit_code == 0
    assert second.stdout.splitlines()[0] == (
        "Делать нечего: все этапы выбранных документов выполнены"
    )


def test_unknown_path_is_user_error(cli) -> None:
    result = cli("process", "нет/такого")

    assert result.exit_code == 1
    assert "Путь не найден: нет/такого — " in result.stderr


def test_process_help_lists_label_and_json(cli) -> None:
    result = cli("process", "--help")

    assert result.exit_code == 0
    assert "--label" in result.stdout
    assert "--json" in result.stdout
