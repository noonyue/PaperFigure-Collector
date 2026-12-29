from pathlib import Path

import pytest

from inventory import Inventory, canonical_label, read_expected_index
from records import ArticleRevision, AssetRendition, AttachmentRecord, FigureRecord
from vor_audit import read_index

ROOT = Path(__file__).resolve().parents[1]


def test_parent_panel_and_same_label_kept_separate():
    revision = ArticleRevision("r")
    parent = FigureRecord("main1", "r", "main", source_label="Figure 1")
    panel = FigureRecord("panel_a", "r", "main", source_label="Figure 1A",
                         panel_id="a", parent_figure_id=parent.figure_id)
    duplicate = FigureRecord("other", "r", "main", source_label="Figure 1")
    attachment = AttachmentRecord("suppl", "r")
    supp = FigureRecord("supp", "r", "supplementary", attachment_id="suppl", source_label="S1")
    assert len(Inventory(revision, [parent, panel, duplicate, supp], attachments=[attachment]).figures) == 4
    with pytest.raises(ValueError, match="parent figure"):
        Inventory(revision, [panel])
    with pytest.raises(ValueError, match="different revision"):
        Inventory(ArticleRevision("author", "author_manuscript"), [parent])


@pytest.mark.parametrize(("category", "label", "normal"), [
    ("graphical_abstract", "GA", "graphical abstract"),
    ("toc_graphic", "TOC", "toc graphic"),
    ("visual_abstract", "Visual-Abstract", "visual abstract"),
    ("main", "Figure 1A", "1a"),
    ("extended_data", "Extended Data Fig. 1", "1"),
    ("supplementary", "Supplementary Figure S1", "s1"),
    ("supplementary", "Supplementary Figure 2", "s2"),
])
def test_normalization(category, label, normal):
    assert canonical_label(category, label) == normal


def test_exact_byte_dedup_preserves_figure_links_and_editions():
    figures = [FigureRecord("a", "r", "graphical_abstract"), FigureRecord("b", "r", "toc_graphic")]
    assets = [
        AssetRendition("one", "a", format="PNG", edition="web_only", sha256="1" * 64),
        AssetRendition("two", "a", format="TIFF", edition="print_only", sha256="2" * 64),
        AssetRendition("three", "b", format="PNG", sha256="1" * 64),
    ]
    inventory = Inventory(ArticleRevision("r"), figures, assets)
    assert inventory.content_groups() == {"1" * 64: ["one", "three"], "2" * 64: ["two"]}
    assert Inventory.from_dict(inventory.to_dict()).assets == assets


def test_legacy_and_versioned_readers_use_the_same_dated_evidence():
    index = ROOT / "examples" / "verification_index.json"
    old, new = read_index(index), read_expected_index(index)
    assert len(old) == len(new)
    for (doi, _), article in new.items():
        assert article.source == old[doi]["source"]
        assert set(article.scope) == set(old[doi]["categories"])
        assert [f.label for f in article.figures] == [f["label"] for f in old[doi]["figures"]]
