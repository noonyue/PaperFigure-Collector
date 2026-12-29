from hashlib import sha256
from pathlib import Path

import pytest

from attachment_inventory import attachment_references, register
from records import ArticleRevision
from supplementary_extractor import extract


def test_reads_jats_attachment_reference():
    xml = b'<article xmlns:xlink="http://www.w3.org/1999/xlink"><supplementary-material id="s"><label>Fig. S1</label><caption><p>Complete caption.</p></caption><media xlink:href="image.tif"/></supplementary-material></article>'
    assert attachment_references(xml) == [
        {"reference": "image.tif", "id": "s", "label": "Fig. S1", "caption": "Complete caption."}
    ]


def test_input_sha_is_checked_and_failure_keeps_source(tmp_path):
    original = tmp_path / "doc.zip"
    raw = b"invalid archive"
    original.write_bytes(raw)
    revision = ArticleRevision("revision")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        register(revision, original, max_bytes=100, expected_sha256="0"*64)
    inv = extract(revision, original, tmp_path/"output")
    assert inv.attachments[0].extraction_status == "failed"
    assert inv.attachments[0].extraction_errors
    assert inv.attachments[0].sha256 == sha256(raw).hexdigest()
    assert original.read_bytes() == raw


def test_repeat_preserves_cache_and_rejects_corruption(tmp_path):
    from PIL import Image
    original = tmp_path / "S1.png"
    Image.new("RGB", (10, 10)).save(original)
    root = tmp_path / "derived"
    revision = ArticleRevision("revision")
    before = original.read_bytes()
    first = extract(revision, original, root)
    second = extract(revision, original, root)
    assert first.assets[0].sha256 == second.assets[0].sha256 == sha256(before).hexdigest()
    assert second.figures[0].category == "unclassified"
    assert original.read_bytes() == before
    (root / second.assets[0].file_path).write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        extract(revision, original, root)


def test_explicit_jats_label_links_parent_panel_and_attachment(tmp_path):
    from PIL import Image
    img = tmp_path / "attachment.png"
    Image.new("RGB", (5, 5)).save(img)
    jats = b'<article><supplementary-material href="attachment.png"><label>Figure S1A</label><caption>Panel details</caption></supplementary-material></article>'
    inv = extract(ArticleRevision("r", xml_sha256=sha256(jats).hexdigest()), img,
                  tmp_path/"output", jats=jats)
    parent, panel = inv.figures
    assert parent.canonical_label == "s1"
    assert panel.parent_figure_id == parent.figure_id
    assert panel.panel_id == "a"
    asset = inv.assets[0]
    assert asset.figure_id == panel.figure_id
    assert asset.provenance["attachment_sha256"] == inv.attachments[0].sha256
    assert asset.provenance["candidate_panels"] == ("a",)
