"""`render_page(..., turn=t)`: a scan turned by recognition is shown upright (feature 12b, T006).

research R-6. The turn happens after drawing: the image and the returned boxes are turned
clockwise by `turn`. A turn by a multiple of 90° is lossless, so the turned PNG must equal
the upright PNG turned by Pillow, pixel for pixel.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageChops

from docreader.pageimage import DPI, render_page
from docreader.pdfpages import open_pdf
from tests.synthetic.make_pdfs import make_contract_ru

BOX = [[60.0, 690.0, 260.0, 712.0]]  # (left, bottom, right, top) in PDF points

# Pillow's transpose that turns an image clockwise by the key
_CLOCKWISE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def _render(tmp_path: Path, name: str, **kwargs: Any) -> tuple[Path, dict[str, Any]]:
    pdf_path = tmp_path / "contract.pdf"
    if not pdf_path.exists():
        make_contract_ru(pdf_path, pages=1)
    pdf = open_pdf(pdf_path)
    try:
        out = tmp_path / f"{name}.png"
        info = render_page(pdf, 1, 0, BOX, out, dpi=DPI, **kwargs)
    finally:
        pdf.close()
    return out, info


def _turned(box: list[float], turn: int, width: float, height: float) -> list[float]:
    """A pixel box `(x0, y0, x1, y1)` of a `width`×`height` image after a clockwise turn."""
    x0, y0, x1, y1 = box
    if turn == 90:
        return [height - y1, x0, height - y0, x1]
    if turn == 180:
        return [width - x1, height - y1, width - x0, height - y0]
    assert turn == 270
    return [y0, width - x1, y1, width - x0]


def test_turn_zero_is_the_old_render(tmp_path: Path) -> None:
    plain, plain_info = _render(tmp_path, "plain")
    zero, zero_info = _render(tmp_path, "zero", turn=0)
    assert plain.read_bytes() == zero.read_bytes()
    assert plain_info == zero_info


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_turned_image_and_boxes(tmp_path: Path, turn: int) -> None:
    upright, upright_info = _render(tmp_path, "upright")
    turned, turned_info = _render(tmp_path, f"turn{turn}", turn=turn)
    w, h = upright_info["width"], upright_info["height"]
    with Image.open(upright) as a, Image.open(turned) as b:
        expected = a.convert("RGB").transpose(_CLOCKWISE[turn])
        assert b.size == expected.size
        assert ImageChops.difference(b.convert("RGB"), expected).getbbox() is None
    if turn == 180:
        assert (turned_info["width"], turned_info["height"]) == (w, h)
    else:
        assert (turned_info["width"], turned_info["height"]) == (h, w)
    assert len(turned_info["boxes"]) == 1
    assert turned_info["boxes"][0] == pytest.approx(
        _turned(upright_info["boxes"][0], turn, w, h), abs=0.11
    )


def test_unknown_turn_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _render(tmp_path, "bad", turn=45)
