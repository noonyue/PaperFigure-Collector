from hashlib import sha256

from PIL import Image

from gallery_index import build_index
from inventory import Inventory
from records import ArticleRevision, AssetRendition, AttachmentRecord, FigureRecord, write_json


def fixture_source(folder, revision, *, panels=False):
    folder.mkdir()
    path = folder / "版面 # 1.png"
    Image.new("RGB", (8, 8), "white").save(path)
    parent = FigureRecord("parent", revision.revision_id, "main", source_label="Fig. 1")
    child = FigureRecord("child", revision.revision_id, "main", parent_figure_id="parent", panel_id="a")
    asset = AssetRendition("asset", "child" if panels else "parent", file_path=path.name,
                           sha256=sha256(path.read_bytes()).hexdigest(), status="downloaded")
    inv = Inventory(revision, [parent, child] if panels else [parent], [asset])
    src = folder / "paper.inventory.json"
    write_json(src, inv.to_dict())
    return src


def test_multi_paper_revision_panel_and_byte_dedup(tmp_path):
    first = fixture_source(tmp_path/"first", ArticleRevision("published", "published", "10.1234/x"), panels=True)
    second = fixture_source(tmp_path/"second", ArticleRevision("author", "author_manuscript", "10.1234/x"))
    third = fixture_source(tmp_path/"third", ArticleRevision("published", "published", "10.1234/y"))
    data = build_index([(p, None) for p in (first, second, third)], tmp_path/"gallery", "Gallery")
    assert data["stats"]["papers"] == 2
    assert data["stats"]["versions"] == 3
    assert data["stats"]["figure_records"] == 4
    assert data["stats"]["figures"] == 3
    assert data["stats"]["downloaded"] == 3
    assert data["stats"]["unique_files"] == 1
    assert data["articles"][0]["figures"][1]["record"]["parent_figure_id"] == "parent"
    assert data["articles"][1]["revision"]["version_kind"] == "author_manuscript"


def test_independent_audit_binding_and_invalid_paper(tmp_path):
    source = fixture_source(tmp_path/"paper", ArticleRevision("publisher", "published", "10.1234/x"))
    bad = tmp_path/"bad.json"
    bad.write_text("[invalid", encoding="utf8")
    rows = [{"status": "matched", "category": "main", "discovered": [{"figure_id": "parent"}]},
            {"status": "missing_record", "category": "main", "expected": {"label": "Figure 2"}}]
    audit = {"doi": "10.1234/x", "revision_id": "publisher", "observed_revision_id": "publisher", "rows": rows}
    sources = [(bad, None), (source, None)]
    result = build_index(sources, tmp_path/"gallery", "Gallery", [audit])
    assert result["stats"]["input_errors"] == 1
    assert result["stats"]["unmatched_figures"] == 1
    assert result["articles"][0]["figures"][0]["audit_status"] == "matched"
    result = build_index(sources, tmp_path/"other", "Gallery", [{**audit, "revision_id": "author"}])
    assert result["articles"][0]["audit_status"] == "not_checked"


def test_categories_remain_distinct_and_unlabelled_repeated_positions_group(tmp_path):
    revision = ArticleRevision("r", "published", "10.1234/source")
    attachment = AttachmentRecord("pdf", "r", original_filename="appendix.pdf")
    view = [FigureRecord(name, "r", category, source_label="Figure 1") for name, category in (
        ("ga", "graphical_abstract"), ("toc", "toc_graphic"), ("va", "visual_abstract"), ("f1", "main"),
    )]
    view.extend(FigureRecord(f"position-{n}", "r", "unclassified", attachment_id="pdf") for n in (1, 2))
    image = tmp_path/"image.png"
    Image.new("RGB", (4, 4)).save(image)
    digest = sha256(image.read_bytes()).hexdigest()
    assets = [AssetRendition(f"item-{n}", f"position-{n}", file_path=image.name, sha256=digest,
                             acquisition_method="pdf_embedded", source_reference=f"page {n}") for n in (1, 2)]
    path = tmp_path/"archive.inventory.json"
    write_json(path, Inventory(revision, view, assets, [attachment]).to_dict())
    data = build_index([(path, None)], tmp_path/"gallery", "Gallery")
    assert all(data["stats"]["categories"][cat] == 1 for cat in ("graphical_abstract", "toc_graphic", "visual_abstract", "main", "unclassified"))
    assert data["stats"]["figure_records"] == 6
    first, second = data["articles"][0]["figures"][-2:]
    assert first["presentation_key"] == second["presentation_key"]
    assert first["assets"][0]["key"] != second["assets"][0]["key"]
