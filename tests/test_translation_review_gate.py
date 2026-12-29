"""Human claims are validated against the actual unchanged QC record."""

from copy import deepcopy
from dataclasses import replace
from bilingual_text import BilingualText
import pytest
from translation_qc import apply_human_reviews, build_qc, CHECKS, digest


def sample():
    text = replace(BilingualText.original("Figure 1. Measured values across two groups."),
                   zh_text="图 1. 两组测量值。", zh_status="machine_translated")
    row = {"id": "QC01", "doi": "10.1234/example", "revision_id": "fixture",
           "figure_label": "Figure 1", "original_text": text.original_text,
           "source_sha256": text.source_sha256, "bilingual": text.to_dict()}
    review = {
        "id": row["id"],
        "doi": row["doi"],
        "source_sha256": row["source_sha256"],
        "translation_sha256": digest(row["bilingual"]["zh_text"]),
        "reviewer": "Unit-test reviewer",
        "review_note": "Explicit test fixture; not a real scientific human audit",
        "verdict": "pass",
        **{key: "pass" for key in CHECKS},
    }
    return row, review


def test_tampered_source_cannot_be_approved_or_write_qc(tmp_path):
    row, review = sample()
    bad = deepcopy(row)
    bad["original_text"] = "CHANGED"
    with pytest.raises(ValueError, match="source"):
        apply_human_reviews({"records": [bad]}, [review])
    output = tmp_path / "must-not-exist"
    with pytest.raises(ValueError, match="source"):
        build_qc({"records": [bad]}, output)
    assert not output.exists()


def test_human_rejection_revokes_previous_pass():
    row, review = sample()
    passed = apply_human_reviews({"records": [row]}, [review])
    rejected = apply_human_reviews(
        passed,
        [
            {
                **review,
                "verdict": "fail",
                "semantic_equivalence": "fail",
                "review_note": "Test-only rejection",
            }
        ],
    )
    result = rejected["records"][0]
    assert result["human_review_status"] == "fail"
    assert result["bilingual"]["zh_status"] == "machine_translated"
    assert result["bilingual"]["reviewed_at"] is None
    assert len(result["review_history"]) == 2
    assert passed["records"][0]["bilingual"]["zh_status"] == "human_reviewed"


def test_review_page_validates_real_text_and_rejects_executable_url(tmp_path):
    row, _ = sample()
    row["source_url"] = "javascript:alert(1)"
    audit = build_qc({"records": [row]}, tmp_path)
    assert audit[0]["source_integrity"] and audit[0]["numeric_multiset"]
    text = (tmp_path / "caption_review.html").read_text(encoding="utf8")
    assert 'href="javascript:' not in text
    assert "https://doi.org/" in text
    with (tmp_path / "human_review_template.csv").open(encoding="utf-8-sig") as f:
        assert "translation_sha256" in f.readline()
