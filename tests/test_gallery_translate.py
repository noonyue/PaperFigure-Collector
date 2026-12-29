"""Text-only completion preserves original bytes and reviewed translations."""

import json
from dataclasses import replace
import pytest
from bilingual_text import BilingualText
from gallery_generator import generate
from gallery_translate import complete_gallery
from translation_engine import TranslationEngine
from translation_providers import UnavailableProvider


class Provider:
    identity = "fill-test:1"
    method = "test"

    def translate(self, text, target, **kw):
        return "神经元恢复。"


def test_completes_existing_gallery_without_changing_assets(tmp_path):
    gallery = tmp_path / "gallery"
    generate([], gallery, "Neurons recover.")
    binary = gallery / "assets/preserved.bin"
    binary.write_bytes(b"ORIGINAL")
    result = complete_gallery(gallery, TranslationEngine(Provider()))
    data = json.loads((gallery / "gallery_data.json").read_text(encoding="utf8"))
    assert data["bilingual"]["title"]["zh_text"] == "神经元恢复。"
    assert data["bilingual"]["title"]["original_text"] == "Neurons recover."
    assert result["completed"] == 1 and result["remaining"] == 0
    assert binary.read_bytes() == b"ORIGINAL"
    assert (gallery / "translation_completion.json").exists()


def test_failure_and_existing_review_never_promoted_or_replaced(tmp_path):
    gallery = tmp_path / "gallery"
    generate([], gallery, "Neurons recover.")
    path = gallery / "gallery_data.json"
    data = json.loads(path.read_text(encoding="utf8"))
    reviewed = replace(
        BilingualText.original("Reviewed source."),
        zh_text="已审核来源。",
        zh_status="human_reviewed",
        reviewer="Test reviewer",
        reviewed_at="2026-11-20T00:00:00+00:00",
    ).to_dict()
    data["review_fixture"] = reviewed
    path.write_text(json.dumps(data), encoding="utf8")
    result = complete_gallery(gallery, TranslationEngine(UnavailableProvider()))
    after = json.loads(path.read_text(encoding="utf8"))
    assert after["review_fixture"] == reviewed and result["completed"] == 0
    assert (
        result["remaining"] == 1
        and after["bilingual"]["title"]["en_text"] == "Neurons recover."
    )


def test_invalid_hash_does_not_overwrite_gallery(tmp_path):
    gallery = tmp_path / "gallery"
    generate([], gallery, "Neurons recover.")
    p = gallery / "gallery_data.json"
    data = json.loads(p.read_text(encoding="utf8"))
    data["bilingual"]["title"]["original_text"] = "tampered"
    p.write_text(json.dumps(data), encoding="utf8")
    before = p.read_bytes()
    with pytest.raises(ValueError):
        complete_gallery(gallery, TranslationEngine(Provider()))
    assert p.read_bytes() == before
