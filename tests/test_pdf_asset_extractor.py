from hashlib import sha256

import pymupdf
import pytest

from pdf_asset_extractor import pdf_assets


def vector_pdf():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.draw_rect(pymupdf.Rect(60, 65, 180, 185), color=(1, 0, 0))
        return doc.tobytes()


def test_preserves_referenced_pdf_object_across_placements():
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 16, 16), False)
    pix.clear_with(255)
    with pymupdf.open() as doc:
        page = doc.new_page()
        xref = page.insert_image(pymupdf.Rect(10, 10, 50, 50), pixmap=pix)
        page.insert_image(pymupdf.Rect(10, 70, 50, 110), xref=xref)
        digest = sha256(doc.xref_stream_raw(xref)).hexdigest()
        content = doc.tobytes()
    assets = list(pdf_assets(content))
    assert len(assets) == 2
    assert {obj["xref"] for obj in assets} == {xref}
    assert {obj["object_sha256"] for obj in assets} == {digest}
    assert len({obj["bbox"] for obj in assets}) == 2


def test_pdf_vector_and_crop_are_separate():
    raw = vector_pdf()
    assets = list(pdf_assets(raw, crops={1: [(52, 55, 198, 198)]}, dpi=144))
    vector, crop = assets
    assert vector["method"] == "pdf_vector_region" and vector["data"].startswith(b"%PDF")
    assert crop["method"] == "pdf_crop" and crop["dpi"] == 144
    assert crop["data"].startswith(b"\x89PNG")
    assert crop["bbox"] == (52, 55, 198, 198)
    assert not crop.get("object_sha256")
    with pytest.raises(ValueError, match="out of range"):
        list(pdf_assets(raw, crops={2: [(52, 55, 198, 198)]}))


def test_full_page_fallback_is_explicit():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 60), "Text only")
        data = doc.tobytes()
    assert not list(pdf_assets(data))
    assert list(pdf_assets(data, render_fallback=True))[0]["method"] == "pdf_page_render"
