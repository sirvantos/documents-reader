"""F-006 (feature 15, T057): one label of a path for the records and the output.

`config.relative_label(path, data_dir)` is the path relative to the data folder when it lies
inside it (links followed, as `config.inside_data_dir`), else only the file name — it never
shows where outside the data folder a file lies. It replaces the copies in `cli`, `evaluation`,
`questions`, `review` and `check_queue`. Written by the main session before the code
(test-first): the implementer must not change it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docreader import config


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data"
    (folder / "eval").mkdir(parents=True)
    return folder


def test_inside_is_relative(data: Path) -> None:
    assert config.relative_label(data / "eval" / "a.csv", data) == "eval/a.csv"


def test_outside_is_the_name_only(data: Path, tmp_path: Path) -> None:
    assert config.relative_label(tmp_path / "elsewhere" / "a.csv", data) == "a.csv"


def test_a_link_out_is_the_name_only(data: Path, tmp_path: Path) -> None:
    target = tmp_path / "secret" / "b.csv"
    target.parent.mkdir()
    target.write_text("x", encoding="utf-8")
    (data / "eval" / "link.csv").symlink_to(target)
    # the name of the path given, not of the target: nothing about the outside is shown
    assert config.relative_label(data / "eval" / "link.csv", data) == "link.csv"


def test_the_folder_itself(data: Path) -> None:
    assert config.relative_label(data, data) == "."


def test_a_relative_data_dir(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(data.parent)
    assert config.relative_label(data / "eval" / "a.csv", Path("data")) == "eval/a.csv"


def test_a_link_inside_is_its_target(data: Path) -> None:
    (data / "eval" / "a.csv").write_text("x", encoding="utf-8")
    (data / "link.csv").symlink_to(data / "eval" / "a.csv")
    assert config.relative_label(data / "link.csv", data) == "eval/a.csv"


def test_an_unresolvable_path_is_its_name(data: Path) -> None:
    assert config.relative_label(data / "a\0b.csv", data) == "a\0b.csv"


def test_one_function_for_every_label() -> None:
    from docreader import blind, check_queue, cli, evaluation, highlight_eval, questions, review

    for module in (blind, check_queue, cli, evaluation, highlight_eval, questions, review):
        assert module.relative_label is config.relative_label  # imported, not a copy


def test_guard_checks_the_path_as_given(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No `~` expansion: the callers write the path as given, so it is checked as given."""
    monkeypatch.chdir(data.parent)
    monkeypatch.setenv("HOME", str(data.parent))
    with pytest.raises(config.UserError):
        config.inside_data_dir(Path("~/data/eval/a.csv"), data)
    with pytest.raises(config.UserError):
        config.inside_data_dir(Path("~nouser/x"), data)  # no RuntimeError either
