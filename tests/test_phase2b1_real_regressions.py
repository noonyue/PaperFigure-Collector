"""Redacted reproductions of failures observed in real Phase 2B.1 samples."""

from pdf_asset_extractor import tile_captions
from supplementary_caption_matcher import parse, match_pdf


def test_plos_series_first_label():
    caption = parse("S1 Fig. Caption body", "publisher XML")
    assert (caption.raw_label, caption.label, caption.text) == (
        "S1 Fig.", "s1", "S1 Fig. Caption body",
    )
    assert parse("S1 Figureless", "text") is None


def test_vertical_components_of_one_pdf_figure_share_candidate_caption():
    bands = [(20, 20, 120, 70), (20, 70, 120, 120), (20, 120, 120, 170),
             (20, 170, 120, 220), (160, 20, 240, 70)]
    images = [{"bbox": box, "xref": ix} for ix, box in enumerate(bands, 1)]
    caption = parse("Figure S1. Shared legend", "PDF", 1, (30, 227, 130, 245))
    assert tile_captions(images, [caption], 1) == dict.fromkeys(bands[:4], caption)


def test_leading_pdf_blank_can_overlap_image_without_matching_internal_label():
    asset = (10, 20, 150, 200)
    caption = parse("Figure S1. Shared legend", "PDF", 3, (10, 192, 150, 220))
    internal = parse("Figure S1. Internal label", "PDF", 3, (10, 192, 150, 198))
    assert match_pdf([caption], 3, asset) is caption
    assert match_pdf([internal], 3, asset) is None
