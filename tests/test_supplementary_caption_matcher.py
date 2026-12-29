import pytest

from supplementary_caption_matcher import match_pdf, parse, pdf_captions


@pytest.mark.parametrize(("string", "label", "panels"), [
    ("Supplementary Figure 1", "s1", ()),
    ("Supplementary Fig. S2. Caption", "s2", ()),
    ("Figure S3", "s3", ()),
    ("Extended Data Fig. 1", "1", ()),
    ("Supplementary Fig. S1A", "s1", ("a",)),
    ("Supplementary Figure S1A–D", "s1", ("a", "b", "c", "d")),
    ("Additional Figure 2 description", "s2", ()),
])
def test_supplementary_labels_from_evidence(string, label, panels):
    cap = parse(string, "PDF or JATS")
    assert (cap.label, cap.panels) == (label, panels)


def test_two_columns_use_placement_and_explicit_continuation():
    pages = [[(10, 100, 100, 140, "Figure S1. First half."),
              (150, 100, 235, 140, "Figure S2. Other column.")],
             [(10, 20, 100, 80, "Figure S1 (continued). Second half.")]]
    captions = pdf_captions(pages)
    assert len(captions) == 2
    left = match_pdf(captions, 1, (15, 10, 95, 90))
    right = match_pdf(captions, 1, (150, 10, 235, 90))
    assert "Second half." in left.text
    assert right.label == "s2"
    assert match_pdf(captions, 1, (10, 0, 240, 90)) is None


def test_filename_and_numbered_main_figure_are_not_labels():
    assert parse("S1.png", "filename") is None
    assert parse("Figure 1. Main figure", "PDF") is None
