"""`[checks] vat_rates`: the list of allowed VAT rates (feature 16, T007; research R-6).

contracts/cli.md «Настройки»: by default `[0, 10, 20, 22]`; not a list of numbers or an
element outside 0–100 is a settings error like any other bad value; the list is part of the checks
fingerprint; the fallback rate `vat_rate` keeps its meaning.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from docreader.checks import settings_fingerprint
from docreader.config import CheckSettings, load_settings
from docreader.errors import EnvironmentProblem


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def _load(data_dir: Path, text: str | None = None) -> CheckSettings:
    if text is not None:
        (data_dir / "settings.toml").write_text(text, encoding="utf-8")
    return load_settings({"DOCREADER_DATA_DIR": str(data_dir)}).checks


def test_default_list(data_dir: Path) -> None:
    assert _load(data_dir).vat_rates == (0.0, 10.0, 20.0, 22.0)
    assert CheckSettings().vat_rates == (0.0, 10.0, 20.0, 22.0)


def test_fallback_rate_unchanged(data_dir: Path) -> None:
    assert _load(data_dir).vat_rate == 20.0
    c = _load(data_dir, "[checks]\nvat_rates = [20]\n")
    assert c.vat_rate == 20.0


def test_list_read_from_file(data_dir: Path) -> None:
    c = _load(data_dir, "[checks]\nvat_rates = [0, 5.5, 20]\nvat_rate = 18\n")
    assert c.vat_rates == (0.0, 5.5, 20.0)
    assert all(isinstance(rate, float) for rate in c.vat_rates)
    assert c.vat_rate == 18.0


@pytest.mark.parametrize("value", ["[0, 100]", "[7.5]"])
def test_bounds_accepted(data_dir: Path, value: str) -> None:
    assert _load(data_dir, f"[checks]\nvat_rates = {value}\n").vat_rates


@pytest.mark.parametrize(
    "value",
    ["20", "\"20\"", "[\"20\"]", "[-1]", "[100.5]", "[true]", "[]", "[20, [10]]", "{a = 1}"],
)
def test_bad_list_rejected(data_dir: Path, value: str) -> None:
    # the same error as every other bad setting (EnvironmentProblem)
    with pytest.raises(EnvironmentProblem, match=r"settings\.toml.*checks\.vat_rates"):
        _load(data_dir, f"[checks]\nvat_rates = {value}\n")


def test_list_is_part_of_the_fingerprint() -> None:
    base = CheckSettings()
    assert settings_fingerprint(replace(base, vat_rates=(0.0, 20.0))) != settings_fingerprint(base)
    assert settings_fingerprint(replace(base)) == settings_fingerprint(base)
