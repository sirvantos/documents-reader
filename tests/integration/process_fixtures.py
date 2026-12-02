"""Shared fixtures of feature 14 (`docreader process`): a synthetic folder and the fakes.

`make_folder` writes one new folder of synthetic contracts: digital ones (text layer,
parseable into clauses) and scanned ones (image pages, recognised by the fake engine).
`install_fakes` replaces the three model services with the fakes of tests/fakes: the
scan pages are recognised by the ideal `TruthEngine` (the truth of the clean scan), the
language model answers with one valid extraction answer per document, the search model
is a `HashEmbedder`. No real model is ever started (DOCREADER_FORBID_MODELS stays set).
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.fakes.embedding import HashEmbedder
from tests.fakes.llm import ScriptedModel
from tests.fakes.ocr import EngineFactorySpy, TruthEngine
from tests.integration.extraction_fixtures import answer, missing_answer
from tests.synthetic import make_pdfs, make_scans

# Digital contracts of feature 05 with an extraction answer each (see extraction_fixtures).
# Two different variants give two different files (different SHA-256).
DIGITAL_VARIANTS: tuple[str, ...] = ("base", "missing")
SCAN_PAGES = 2
DIGITAL_ANSWERS: dict[str, str] = {"base": answer(), "missing": missing_answer()}


@dataclass
class Fakes:
    engine: TruthEngine
    model: ScriptedModel
    embedder: HashEmbedder
    engine_spy: EngineFactorySpy | None = None


def make_folder(
    tmp_path: Path,
    scans: int = 1,
    digital: int = 2,
    names: list[str] | None = None,
) -> Path:
    """Write `digital` digital and `scans` scanned contracts into a new folder `in`.

    Digital files come first, then the scans. `names` gives the file names (one per file,
    same order); without it the files are called `contract-N.pdf` and `scan-N.pdf`.
    The truth files of the scans are written outside the folder, so the folder holds
    only the contracts.
    """
    if digital > len(DIGITAL_VARIANTS):
        raise ValueError(f"at most {len(DIGITAL_VARIANTS)} digital contracts, got {digital}")
    total = digital + scans
    if names is not None and len(names) != total:
        raise ValueError(f"names must give {total} file names, got {len(names)}")
    folder = tmp_path / "in"
    folder.mkdir()
    generated = tmp_path / "generated"
    generated.mkdir()
    wanted = names or (
        [f"contract-{i}.pdf" for i in range(1, digital + 1)]
        + [f"scan-{i}.pdf" for i in range(1, scans + 1)]
    )
    for index, variant in enumerate(DIGITAL_VARIANTS[:digital]):
        make_pdfs.make_extraction_contract(generated / wanted[index], variant)
        shutil.copy(generated / wanted[index], folder / wanted[index])
    for index in range(scans):
        name = wanted[digital + index]
        make_scans.make_scan_clean(generated / name, pages=SCAN_PAGES)
        shutil.copy(generated / name, folder / name)
    return folder


def install_fakes(use_engine, use_model, use_embedder, documents: int) -> Fakes:
    """Install the three fakes for a run over `documents` documents; return them.

    The model gets one answer per document, one chat request each, in the order the
    documents are added: the answers of the digital variants in the order of
    `DIGITAL_VARIANTS` (each one is right for its own text), then `answer()` for every
    further document (a scan's text does not contain the quotes, so its extraction ends
    in `needs_review`). The engine is the ideal one for the clean scan: its truth is
    regenerated in a scratch folder, since make_scans writes the truth next to the PDF.
    The `pages` of the engine are the scan pages of the truth, repeated for up to 16
    scans (one engine call per scan page).
    """
    with tempfile.TemporaryDirectory() as scratch:
        make_scans.make_scan_clean(Path(scratch) / "truth.pdf", pages=SCAN_PAGES)
        truth: dict[str, Any] = json.loads(
            (Path(scratch) / "truth.truth.json").read_text(encoding="utf-8")
        )
    scan_pages = [p["page"] for p in truth["pages"] if p["kind"] == "scan"]
    engine = TruthEngine(truth, pages=scan_pages * 16)
    spy = use_engine(engine)
    scripted = [DIGITAL_ANSWERS[v] for v in DIGITAL_VARIANTS]
    scripted += [answer() for _ in range(max(0, documents - len(scripted)))]
    model = use_model(ScriptedModel(*scripted[:documents]))
    embedder = use_embedder(HashEmbedder())
    return Fakes(engine=engine, model=model, embedder=embedder, engine_spy=spy)
