from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import sqlite3
import pytest
from bilingual_text import BilingualText
from scientific_glossary import ScientificGlossary, encode_translation
from translation_cache import TranslationCache
from translation_engine import TranslationEngine
from translation_providers import (
    CompatibleAPIProvider,
    FileProvider,
    UnavailableProvider,
)
from translation_qc import apply_human_reviews, digest
from gallery_generator import generate
from bilingual_reports import REASONS


def test_statistics_exponent_units_and_real_panels():
    g = ScientificGlossary()
    masked, tokens = g.protect(
        "( A – F ) P = 1e-5; a–c; 20 hours and 60 minutes; 10 μM.", "zh-CN"
    )
    assert " hours" in masked and " minutes" in masked
    assert not any(t.original in {"20 h", "60 min"} for t in tokens)
    assert any(t.original == "P = 1e-5" for t in tokens)
    assert any(t.original == "( A – F )" for t in tokens)
    assert any(t.original == "a–c" for t in tokens)
    assert g.restore(masked, tokens).startswith("( A – F ) P = 1e-5")


def test_panel_reordering_rejected():
    g = ScientificGlossary()
    masked, tokens = g.protect("(a) dose 1. (b) dose 2.", "zh-CN")
    order = (
        masked.replace(tokens[0].marker, "TEMP")
        .replace(
            next(t.marker for t in tokens if t.original == "(b)"), tokens[0].marker
        )
        .replace("TEMP", next(t.marker for t in tokens if t.original == "(b)"))
    )
    with pytest.raises(ValueError, match="panel order"):
        g.restore(order, tokens)


def test_prefixes_are_not_scientific_identifiers():
    g = ScientificGlossary()
    masked, tokens = g.protect(
        "Parkinson disease in ≥3 cells with MPTP-induced damage.", "zh-CN"
    )
    assert not any(t.original == "Parkin" or t.original == "n ≥3" for t in tokens)
    assert any(t.original == "MPTP" for t in tokens)
    assert "induced" in masked


def test_wrong_language_never_counts_as_translated():
    class Echo:
        identity = "echo:1"
        method = "test"

        def translate(self, text, target, **kw):
            return text

    value = TranslationEngine(Echo()).translate("Neurons recover after stress.")
    assert value.zh_status == "pending" and value.en_text == value.original_text


@pytest.mark.parametrize(
    "content",
    [
        "translation: null",
        "- wrong\n- format",
        "translation:\n  provider: missing",
        "not-a-mapping",
    ],
)
def test_bad_configuration_is_non_blocking(tmp_path, content):
    config = tmp_path / "config.yaml"
    config.write_text(content, encoding="utf8")
    e = TranslationEngine.configured(config)
    r = e.translate("Neurons recover.")
    assert r.zh_status == "pending" and r.en_text == r.original_text


def test_corrupt_cache_closes_connections_and_falls_back(tmp_path):
    cache = tmp_path / "bad.sqlite"
    cache.write_bytes(b"not sqlite")
    config = tmp_path / "config.yaml"
    config.write_text(
        "translation:\n  provider: none\ncache_path: bad.sqlite\n", encoding="utf8"
    )
    e = TranslationEngine.configured(config)
    assert e.translate("Neurons recover.").zh_status == "pending"
    # Windows allows this only after the failed sqlite connection has been closed.
    cache.unlink()


def test_malformed_existing_companion_is_ignored():
    r = TranslationEngine().translate("Neurons recover.", existing="bad")
    assert r.zh_status == "pending" and r.en_text == r.original_text


def test_file_provider_multiline_translation(tmp_path):
    raw = "(a) Neurons recover.\n\n(b) Neurons survive; n = 6."
    translation = "(a) 神经元恢复。\n\n(b) 神经元存活；n = 6."
    p = tmp_path / "translations.json"
    p.write_text(
        json.dumps(
            {
                "translations": [
                    {
                        "original_text": raw,
                        "target_language": "zh-CN",
                        "translated_text": translation,
                    }
                ]
            }
        ),
        encoding="utf8",
    )
    r = TranslationEngine(FileProvider(p)).translate(raw)
    assert r.zh_text == translation and r.original_text == raw


def test_glossary_content_fingerprint_changes_with_same_version():
    a = ScientificGlossary(terms=[{"en": "fission", "zh": "分裂"}])
    b = ScientificGlossary(terms=[{"en": "fission", "zh": "裂变"}])
    assert a.fingerprint != b.fingerprint


def test_model_api_request_and_secret_free_failure(monkeypatch):
    seen = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "神经元恢复。"}}]}

    def post(url, **kw):
        seen.update(url=url, **kw)
        return Response()

    monkeypatch.setattr("translation_providers.requests.post", post)
    monkeypatch.setenv("TEST_TRANSLATION_SECRET", "not-in-output")
    p = CompatibleAPIProvider(
        base_url="http://localhost:11434/v1",
        model="local",
        model_version="digest-1",
        api_key_env="TEST_TRANSLATION_SECRET",
    )
    r = TranslationEngine(p).translate("Neurons recover.")
    assert r.zh_text == "神经元恢复。"
    assert seen["allow_redirects"] is False and seen["json"]["model"] == "local"
    assert "not-in-output" not in json.dumps(asdict(r))
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"


def test_api_endpoint_rejects_embedded_secrets_and_remote_cleartext():
    for url in [
        "https://user:secret@example.com/v1",
        "https://example.com/v1?key=secret",
        "http://example.com/v1",
    ]:
        with pytest.raises(ValueError):
            CompatibleAPIProvider(base_url=url, model="m", model_version="1")


def test_review_requires_all_evidence_and_matching_two_hashes():
    record = BilingualText.original("Neurons recover.")
    data = {"records": [{"id": "QC01", "bilingual": asdict(record)}]}
    with pytest.raises(ValueError):
        apply_human_reviews(data, [{"id": "QC01", "verdict": "pass"}])
    unchanged = apply_human_reviews(data, [{"id": "QC01", "verdict": "pending"}])
    assert unchanged["records"][0]["bilingual"]["zh_status"] == "pending"


def test_real_caption_corpus_integrity_and_qa():
    default = Path(__file__).resolve().parents[1] / "research/phase2d2/translation_results.json"
    if "PFC_QC_CORPUS" not in os.environ and not default.exists():
        pytest.skip("Set PFC_QC_CORPUS to the private 30-caption translation_results.json")
    rows = json.loads(Path(os.environ.get("PFC_QC_CORPUS", default)).read_text(encoding="utf8"))[
        "records"
    ]
    assert len(rows) >= 30
    assert {"graphical_abstract", "main", "extended_data", "supplementary"} <= {
        r["category"] for r in rows
    }
    for row in rows:
        r = BilingualText.from_dict(row["bilingual"])
        assert r.source_sha256 == digest(row["original_text"]) == row["source_sha256"]
        assert (
            r.original_text == row["original_text"]
            and r.zh_status == "machine_translated"
        )
        assert r.reviewed_at is None and row["human_review_status"] == "pending"


def test_gallery_default_and_xss_source_preservation(tmp_path):
    title = "</script><img src=x onerror=alert(1)> 中文"
    data = generate([], tmp_path / "gallery", title)
    assert data["bilingual"]["title"]["original_text"] == title
    html = (tmp_path / "gallery/index.html").read_text(encoding="utf8")
    assert "<img src=x onerror=alert(1)>" not in html
    assert 'value="bilingual" selected' in html
    assert data["presentation"]["default_language"] == "bilingual"
    assert (tmp_path / "gallery/assets/bilingual.js").exists()
    assert data["stats"]["papers"] == 0


def test_screening_reason_map_covers_actual_eligibility_codes():
    source = (
        Path(__file__).resolve().parents[1] / "scripts/paper_screening.py"
    ).read_text(encoding="utf8")
    literals = set(
        re.findall(r'(?:append|review.append|reject.append)\("([a-z_]+)"\)', source)
    )
    assert literals <= set(REASONS)
