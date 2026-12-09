"""The output of `docreader process` holds no file names and no contract text (T010).

research R-11, analyze C1; FR-008. Critical: a privacy guard (CLAUDE.md «Model routing»).
The whole output (text and `--json`) may be sent to the agent on real contracts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from docreader import reading
from tests.fakes.ocr import TruthEngine
from tests.integration.process_fixtures import install_fakes, make_folder

NAMES = ["Договор_Ромашка_Лютик.pdf", "Соглашение_Незабудка.pdf", "Скан_Подснежник.pdf"]
REJECTED = "Смета_Василёк.txt"
SECRET = "ТАЙНАЯ_ФРАЗА_ИЗ_ДОГОВОРА"  # noqa: S105 — not a password: marker text that must stay out of the output


def forbidden_words() -> list[str]:
    words = []
    for name in [*NAMES, REJECTED]:
        words += [name, name.rsplit(".", 1)[0]]
    return words


def contract_lines(db) -> list[str]:
    """Lines of the stored contract texts long enough to be recognisable."""
    lines: list[str] = []
    for (text,) in db.execute("SELECT text FROM document_text"):
        lines += [line.strip() for line in text.splitlines() if len(line.strip()) >= 16]
    return lines


@pytest.fixture
def named_folder(cli, tmp_path, use_engine, use_model, use_embedder):
    folder = make_folder(tmp_path, scans=1, digital=2, names=NAMES)
    (folder / REJECTED).write_text("не договор", encoding="utf-8")
    fakes = install_fakes(use_engine, use_model, use_embedder, documents=3)
    return folder, fakes


@pytest.mark.parametrize("as_json", [False, True])
def test_output_has_no_file_names_and_no_contract_text(cli, db, named_folder, as_json) -> None:
    folder, _ = named_folder
    args = ["process", folder] + (["--json"] if as_json else [])
    result = cli(*args)

    assert result.exit_code == 0, (result.stdout, result.stderr)
    output = result.stdout + result.stderr
    for word in forbidden_words():
        assert word not in output, word
    lines = contract_lines(db)
    assert lines, "the contracts were read"
    for line in lines:
        assert line not in output, line
    if as_json:
        summary = json.loads(result.stdout.splitlines()[-1])
        assert summary["event"] == "summary"
        assert summary["intake"]["rejected"] == {"формат не поддерживается": 1}
    else:
        assert "Отклонено при приёме: формат не поддерживается — 1" in result.stdout


@dataclass
class SecretEngine:
    """Delegates to the truth engine, but its first call raises with a secret message."""

    inner: TruthEngine
    calls: int = 0

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def version(self) -> str:
        return self.inner.version

    def recognize(self, image):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError(f"сбой на строке «{SECRET}»")
        return self.inner.recognize(image)


@pytest.mark.parametrize("as_json", [False, True])
def test_exception_text_in_stored_reasons_is_not_printed(
    cli, db, named_folder, use_engine, monkeypatch, as_json
) -> None:
    folder, fakes = named_folder
    use_engine(SecretEngine(fakes.engine))
    real_read_page = reading._read_page

    def read_page(page, info, settings, continues, recognition, doc_id):
        if doc_id == "D-0001":
            raise ValueError(f"не читается «{SECRET}»")
        return real_read_page(page, info, settings, continues, recognition, doc_id)

    monkeypatch.setattr(reading, "_read_page", read_page)

    result = cli("process", folder, *(["--json"] if as_json else []))

    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert SECRET not in result.stdout + result.stderr
    stored = db.execute(
        "SELECT document_id, stage FROM stage_status WHERE reason LIKE %s ORDER BY stage",
        (f"%{SECRET}%",),
    ).fetchall()
    # the reading of D-0001 and the recognition of the document whose scan page came first
    assert [stage for _, stage in stored] == ["reading", "recognition"], stored
    recognised = stored[1][0]
    shown = result.stdout
    assert "ошибка чтения — подробности: docreader show D-0001" in shown
    assert f"ошибкой распознавания — подробности: docreader show {recognised}" in shown
