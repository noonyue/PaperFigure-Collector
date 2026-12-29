from dataclasses import replace
from hashlib import sha256

import pytest

from figure_audit import audit
from inventory import ExpectedFigure, ExpectedInventory, Inventory, VerificationScope
from records import ArticleRevision, AssetRendition, FigureRecord

URL = "https://example.org/publisher/figure-index"
DOI = "10.1234/audit"
REV = ArticleRevision("pmc:PMC12345.1", "published", DOI, version_verified=True)
REF = {"kind": "publisher_page", "url": URL, "checked_on": "2026-11-17"}


def expected(label="Fig. 1", category="main", key="expected_1", **details):
    return ExpectedFigure(key, category, label, "Page 4", URL, **details)


def reference(*rows, scope=None):
    categories = {row.category: VerificationScope("complete", "Figures list", URL) for row in rows}
    return ExpectedInventory(REV, REF, scope or categories, rows)


def observed(label="Figure 1", category="main", key="found_1", **details):
    return FigureRecord(key, REV.revision_id, category, source_label=label, **details)


def byte_record(tmp_path, key="found_1"):
    data = b"file bytes"
    (tmp_path / "image.png").write_bytes(data)
    return AssetRendition("asset", key, file_path="image.png", sha256=sha256(data).hexdigest(), status="downloaded")


def test_distinguishes_missing_record_missing_asset_and_unchecked_scope(tmp_path):
    result = audit(reference(expected(), expected("Fig. 2", key="two")),
                   Inventory(REV, [observed(), observed("S1", "supplementary", "supp")]), tmp_path)
    assert [row["status"] for row in result.rows] == ["missing_asset", "missing_record", "not_checked"]
    assert result.counts["missing_count"] == 2
    assert result.categories["graphical_abstract"]["status"] == "not_checked"


def test_rehashes_reports_mismatched_caption_and_extra_record(tmp_path):
    good = byte_record(tmp_path)
    result = audit(reference(expected(caption="Published caption.")),
                   Inventory(REV, [observed(caption="A different caption."),
                                   observed("Fig 2", key="extra")], [good]), tmp_path)
    assert [row["status"] for row in result.rows] == ["caption_mismatch", "extra_record"]
    assert result.rows[0]["assets"][0]["actual_sha256"] == good.sha256
    assert result.counts["verified_asset_count"] == 1
    assert result.counts["caption_mismatch_count"] == 1
    assert result.counts["rights_unknown_count"] == 2
    (tmp_path / "image.png").write_bytes(b"changed")
    result = audit(reference(expected()), Inventory(REV, [observed()], [good]), tmp_path)
    assert result.rows[0]["assets"][0]["status"] == "hash_mismatch"
    assert result.counts["verified_asset_count"] == 0


def test_discriminates_same_label_by_locator_and_never_by_caption(tmp_path):
    a = observed(source_figure_id="a", caption="Identical")
    b = observed(key="b", source_figure_id="b", caption="Other")
    inventory = Inventory(REV, [a, b], [byte_record(tmp_path)])
    ambiguous = audit(reference(expected(caption="Identical")), inventory, tmp_path)
    assert ambiguous.rows[0]["status"] == "ambiguous"
    matched = audit(reference(expected(source_figure_id="a")), inventory, tmp_path)
    assert [row["status"] for row in matched.rows] == ["matched", "extra_record"]


@pytest.mark.parametrize("revision", [
    ArticleRevision("pmc:PMC12345.2", "published", DOI, version_verified=True),
    ArticleRevision("pmc:PMC12345.1", "author_manuscript", DOI, version_verified=True),
])
def test_version_does_not_match_despite_same_doi_and_label(tmp_path, revision):
    row = replace(observed(), revision_id=revision.revision_id)
    result = audit(reference(expected()), Inventory(revision, [row]), tmp_path)
    assert result.status == "version_mismatch"
    assert result.counts["matched_count"] == 0
    assert result.counts["version_mismatch_count"] == 1


def test_parent_only_scope_does_not_turn_panels_into_main_figures(tmp_path):
    panel = observed("Fig 1A", key="a", panel_id="a", parent_figure_id="found_1")
    result = audit(reference(expected()), Inventory(REV, [observed(), panel], [byte_record(tmp_path)]), tmp_path)
    assert [r["status"] for r in result.rows] == ["matched", "not_checked"]
    assert result.counts["matched_count"] == 1
    ref = reference(expected(), expected("Fig. 2A", key="panel_2", panel_id="a"))
    result = audit(ref, Inventory(REV, [observed(), panel], [byte_record(tmp_path)]), tmp_path)
    assert [r["status"] for r in result.rows] == ["matched", "missing_record", "not_checked"]


def test_confirmed_absence_requires_explicit_evidence(tmp_path):
    with pytest.raises(ValueError, match="explicit evidence"):
        reference(scope={"graphical_abstract": VerificationScope("confirmed_not_provided", "Abstract", URL)})
    scope = VerificationScope("confirmed_not_provided", "Abstract and figures list", URL, "Explicitly reviewed")
    ref = reference(scope={"graphical_abstract": scope})
    result = audit(ref, Inventory(REV, [observed()]), tmp_path)
    assert result.categories["graphical_abstract"]["status"] == "confirmed_not_provided"
    ga = observed("GA", "graphical_abstract")
    assert audit(ref, Inventory(REV, [ga]), tmp_path).categories["graphical_abstract"]["status"] == "needs_review"


def test_toc_graphic_and_extended_data_have_independent_counts(tmp_path):
    ref = reference(expected("Graphical Abstract", "graphical_abstract", "ga"),
                    expected("Figure 1", "main", "main"), expected("Extended Data Fig 1", "extended_data", "ed"))
    figures = [observed(), observed("Extended Data Fig 1", "extended_data", "ed"), observed("TOC", "toc_graphic", "toc")]
    result = audit(ref, Inventory(REV, figures, [byte_record(tmp_path)]), tmp_path)
    assert result.categories["main"]["matched_count"] == 1
    assert result.categories["extended_data"]["missing_count"] == 1
    assert result.categories["graphical_abstract"]["missing_count"] == 1
    assert result.categories["toc_graphic"]["status"] == "not_checked"


def test_rendition_with_wrong_revision_and_escaping_path(tmp_path):
    good = byte_record(tmp_path)
    wrong = replace(good, asset_id="wrong", source_version_id="PMC12345.2")
    escape = replace(good, asset_id="escape", file_path="../image.png")
    foreign_doi = replace(good, asset_id="foreign", source_doi="10.1234/other")
    result = audit(reference(expected()), Inventory(REV, [observed()], [good, wrong, escape, foreign_doi]), tmp_path)
    assert result.rows[0]["status"] == "version_mismatch"
    assert [a["status"] for a in result.rows[0]["assets"]] == [
        "verified", "version_mismatch", "invalid_path", "version_mismatch",
    ]


def test_unrecorded_hash_is_recomputed_without_confirming_file(tmp_path):
    asset = byte_record(tmp_path)
    result = audit(reference(expected()), Inventory(REV, [observed()], [replace(asset, sha256=None)]), tmp_path)
    check = result.rows[0]["assets"][0]
    assert check["actual_sha256"] == asset.sha256
    assert check["status"] == "missing_hash"
    assert result.counts["verified_asset_count"] == 0
