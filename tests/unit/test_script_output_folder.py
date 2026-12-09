"""F-002 (feature 15): the measurement scripts write files with contract values only inside
the data folder, and check that before any model or database work."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from docreader.config import output_folder
from docreader.errors import EnvironmentProblem, UserError

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # @dataclass looks its module up there
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    data = tmp_path / "data"
    (data / "questions").mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    monkeypatch.setenv("DOCREADER_DATA_DIR", str(data))
    return data, outside


# --- config.output_folder ------------------------------------------------------------


def test_output_folder_inside(folders: tuple[Path, Path]) -> None:
    data, _ = folders
    assert output_folder(data / "questions") == (data / "questions").resolve()
    assert output_folder(data) == data.resolve()  # the folder itself is allowed here


def test_output_folder_outside_refused(folders: tuple[Path, Path]) -> None:
    _, outside = folders
    with pytest.raises(UserError, match="вне папки данных"):
        output_folder(outside)


def test_output_folder_symlink_out_refused(folders: tuple[Path, Path]) -> None:
    data, outside = folders
    (data / "link").symlink_to(outside)
    with pytest.raises(UserError, match="вне папки данных"):
        output_folder(data / "link")


def test_output_folder_needs_the_data_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DOCREADER_DATA_DIR", raising=False)
    with pytest.raises(EnvironmentProblem):
        output_folder(tmp_path)


# --- the scripts: refused before measuring ---------------------------------------------


def _no_work(*_args: object, **_kwargs: object) -> object:
    raise AssertionError("work started before the output folder was checked")


def _questions_outside(outside: Path) -> Path:
    questions = outside / "q.toml"
    questions.write_text("", encoding="utf-8")
    return questions


@pytest.mark.parametrize("name", ["quickstart_answers", "quickstart_table", "quickstart_search"])
def test_measurements_refuse_questions_outside(
    name: str,
    folders: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, outside = folders
    module = _load(name)
    monkeypatch.setattr(module, "_measure", _no_work)
    monkeypatch.setattr(module, "read_questions", _no_work)
    questions = _questions_outside(outside)
    assert module.main(["--questions", str(questions)]) == 1
    assert "вне папки данных" in capsys.readouterr().err
    assert sorted(p.name for p in outside.iterdir()) == ["q.toml"]


def test_routing_refuses_questions_outside(
    folders: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, outside = folders
    module = _load("quickstart_routing")
    monkeypatch.setattr(module, "read_questions", _no_work)
    questions = _questions_outside(outside)
    assert module.main(["--table", str(questions)]) == 1
    assert "вне папки данных" in capsys.readouterr().err
    assert sorted(p.name for p in outside.iterdir()) == ["q.toml"]


def test_make_search_questions_refuses_out_outside(
    folders: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, outside = folders
    module = _load("make_search_questions")
    monkeypatch.setattr(module, "connect", _no_work)
    target = outside / "set.toml"
    assert module.main(["--out", str(target)]) == 1
    assert "вне папки данных" in capsys.readouterr().err
    assert not target.exists()


class Reached(Exception):
    """The work began: the output folder was accepted."""


def _reached(*_args: object, **_kwargs: object) -> object:
    raise Reached


@pytest.mark.parametrize("name", ["quickstart_answers", "quickstart_table", "quickstart_search"])
def test_measurements_accept_questions_inside(
    name: str, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = folders
    module = _load(name)
    monkeypatch.setattr(module, "read_questions", _reached)
    questions = data / "questions" / "q.toml"
    questions.write_text("", encoding="utf-8")
    with pytest.raises(Reached):
        module.main(["--questions", str(questions)])


def test_routing_accepts_questions_inside(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = folders
    module = _load("quickstart_routing")
    monkeypatch.setattr(module, "read_questions", _reached)
    questions = data / "questions" / "q.toml"
    questions.write_text("", encoding="utf-8")
    with pytest.raises(Reached):
        module.main(["--table", str(questions)])


def test_make_search_questions_accepts_out_inside(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = folders
    module = _load("make_search_questions")
    monkeypatch.setattr(module, "connect", _reached)
    with pytest.raises(Reached):
        module.main(["--out", str(data / "questions" / "set.toml")])


def test_make_search_questions_refuses_a_link_out(
    folders: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # an existing --out inside the data folder that links to a file outside it
    data, outside = folders
    module = _load("make_search_questions")
    monkeypatch.setattr(module, "connect", _no_work)
    victim = outside / "victim.toml"
    victim.write_text("old", encoding="utf-8")
    link = data / "questions" / "set.toml"
    link.symlink_to(victim)
    assert module.main(["--out", str(link), "--force"]) == 1
    assert "вне папки данных" in capsys.readouterr().err
    assert victim.read_text(encoding="utf-8") == "old"


@pytest.mark.parametrize(
    ("name", "args"),
    [("quickstart_routing", ["--table"]), ("make_search_questions", ["--out"])],
)
def test_without_the_data_folder_exit_2(
    name: str,
    args: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DOCREADER_DATA_DIR", raising=False)
    module = _load(name)
    for attr in ("read_questions", "connect"):
        if hasattr(module, attr):
            monkeypatch.setattr(module, attr, _no_work)
    assert module.main([*args, str(tmp_path / "q.toml")]) == 2
