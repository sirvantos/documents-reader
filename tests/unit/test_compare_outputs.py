"""The before/after comparison of command output (feature 15, research R-5).

Pure functions only: no database, no commands are run here.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "compare_outputs.py"
spec = importlib.util.spec_from_file_location("compare_outputs", SCRIPT)
assert spec is not None and spec.loader is not None
co = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = co  # @dataclass looks its module up there
spec.loader.exec_module(co)


# --- the guard (privacy: never a working database or data folder) -----------------


def test_refusal_accepts_throwaway_database_and_temp_folder(tmp_path: Path) -> None:
    home = tmp_path / "home"
    data = tmp_path / "tmp" / "compare-data"
    assert co.refusal("docreader_test_compare_123", data, repo=REPO, home=home) is None


@pytest.mark.parametrize("name", ["docreader", "docreader_demo", "postgres", "", "docreader_tes"])
def test_refusal_rejects_database_without_test_prefix(tmp_path: Path, name: str) -> None:
    reason = co.refusal(name, tmp_path / "data", repo=REPO, home=tmp_path / "home")
    assert reason is not None
    assert "docreader_test_" in reason


def test_refusal_rejects_working_data_folder(tmp_path: Path) -> None:
    home = tmp_path / "home"
    for data in (home / "docreader-data", home / "docreader-data" / "sub"):
        reason = co.refusal("docreader_test_x", data, repo=REPO, home=home)
        assert reason is not None
        assert "docreader-data" in reason


def test_refusal_rejects_data_folder_inside_repository(tmp_path: Path) -> None:
    for data in (REPO, REPO / "tests" / "out"):
        reason = co.refusal("docreader_test_x", data, repo=REPO, home=tmp_path / "home")
        assert reason is not None
        assert "репозитори" in reason


def test_refusal_resolves_symlinks(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "docreader-data").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(home / "docreader-data")
    assert co.refusal("docreader_test_x", link, repo=REPO, home=home) is not None


# --- normalisation: only what differs between two runs of the same code ------------


def _ctx(tmp_path: Path) -> object:
    return co.Context(
        data_dir=tmp_path / "data-abc",
        database="docreader_test_compare_4242",
        version="c8f395b-dirty",
        today="2026-12-09",
    )


def test_normalize_replaces_run_specific_values(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    text = (
        f"Отчёт: {tmp_path / 'data-abc'}/reports/intake-1.json\n"
        "База docreader_test_compare_4242, код c8f395b-dirty\n"
        "Начато 2026-12-09T10:11:12.345+00:00, закончено 2026-12-09 10:11:15\n"
        "Добавлен 2026-12-09\n"
        "Время 12,3 с; всего 0:03:30; 0.25 s\n"
    )
    out = co.normalize(text, ctx)
    assert str(tmp_path) not in out
    assert "docreader_test_compare_4242" not in out
    assert "c8f395b-dirty" not in out
    assert "2026-12-09" not in out
    assert "12,3 с" not in out and "0:03:30" not in out and "0.25 s" not in out
    # labels keep the shape of the line
    assert out.count("\n") == text.count("\n")
    assert out.startswith("Отчёт: <data>/reports/intake-1.json\n")


def test_normalize_keeps_everything_else(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    text = (
        "D-0001  договор-01.pdf  12 стр.  готово\n"
        "Дата окончания 2027-03-31; сумма 1 200 000,60 руб.\n"
        "пункт 5.2 — 3 подпункта\n"
        '{"id": "D-0001", "pages": 12, "run_id": 3}\n'
    )
    assert co.normalize(text, ctx) == text


# --- snapshot format and comparison --------------------------------------------------


def _entries() -> list[object]:
    return [
        co.Entry(command="docreader list", exit_code=0, output="D-0001  a.pdf\nD-0002  b.pdf\n"),
        co.Entry(command="docreader show D-0001 --json", exit_code=0, output='{"id": "D-0001"}\n'),
        co.Entry(command="docreader process", exit_code=2, output="Остановлено\n"),
    ]


def test_snapshot_round_trips() -> None:
    entries = _entries()
    assert co.parse_snapshot(co.format_snapshot(entries)) == entries


def test_snapshot_round_trips_output_without_final_newline() -> None:
    entries = [co.Entry(command="docreader text D-0001", exit_code=0, output="строка")]
    assert co.parse_snapshot(co.format_snapshot(entries)) == entries


def test_compare_equal_snapshots_has_no_differences() -> None:
    assert co.compare(_entries(), _entries()) == []


def test_compare_names_command_and_first_differing_line() -> None:
    after = _entries()
    after[0] = co.Entry(
        command="docreader list", exit_code=0, output="D-0001  a.pdf\nD-0002  c.pdf\n"
    )
    diffs = co.compare(_entries(), after)
    assert len(diffs) == 1
    assert "docreader list" in diffs[0]
    assert "2" in diffs[0]  # line number
    assert "b.pdf" in diffs[0] and "c.pdf" in diffs[0]


def test_compare_reports_exit_code_and_missing_commands() -> None:
    after = _entries()[:2]
    after[1] = co.Entry(
        command="docreader show D-0001 --json", exit_code=1, output='{"id": "D-0001"}\n'
    )
    diffs = co.compare(_entries(), after)
    assert any("docreader show D-0001 --json" in d and "1" in d for d in diffs)
    assert any("docreader process" in d for d in diffs)
