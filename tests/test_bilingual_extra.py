from dataclasses import asdict, replace
from collections import Counter
from hashlib import sha256
from pathlib import Path
import csv, json
import pytest
from bilingual_text import BilingualText
from translation_engine import TranslationEngine
from translation_cache import TranslationCache
from translation_providers import (
    CompatibleAPIProvider,
    FileProvider,
    TranslationUnavailable,
)
from scientific_glossary import ScientificGlossary
from translation_qc import apply_human_reviews, CHECKS, digest
from bilingual_reports import companions
from gallery_generator import generate
import jsonschema


def test_json_schema_validates_actual_and_rejects_review_without_identity():
    schema = json.loads(
        (
            Path(__file__).resolve().parents[1] / "schemas/bilingual_text.schema.json"
        ).read_text()
    )
    record = BilingualText.original("Neurons recover.").to_dict()
    jsonschema.validate(record, schema)
    record["zh_status"] = "human_reviewed"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(record, schema)


def test_inline_bilingual_and_numeric_inconsistency():
    original = "线粒体分裂 / Mitochondrial fission"
    r = TranslationEngine().translate(original)
    assert r.source_language == "mul" and r.original_text == original
    assert r.en_text == "Mitochondrial fission"
    r = TranslationEngine().translate("样本 n = 6\n\nSample n = 7")
    assert "bilingual_numeric_mismatch" in r.issues


def test_human_approval_is_explicit_and_bound_to_both_texts():
    original = "Neurons recover."
    r = replace(
        BilingualText.original(original),
        zh_text="神经元恢复。",
        zh_status="machine_translated",
        translator_or_model="test:1",
        translation_method="test",
    )
    data = {
        "records": [
            {
                "id": "QC01",
                "original_text": r.original_text,
                "source_sha256": r.source_sha256,
                "bilingual": asdict(r),
            }
        ]
    }
    review = {
        "id": "QC01",
        "verdict": "pass",
        "reviewer": "Test-only fixture reviewer",
        "review_note": "Unit-test fixture, not a real research approval",
        "source_sha256": r.source_sha256,
        "translation_sha256": digest(r.zh_text),
        **{key: "pass" for key in CHECKS},
    }
    result = apply_human_reviews(data, [review])["records"][0]["bilingual"]
    assert result["zh_status"] == "human_reviewed" and result["reviewed_at"]
    assert data["records"][0]["bilingual"]["zh_status"] == "machine_translated"
    for change in [
        {"reviewer": ""},
        {"semantic_equivalence": ""},
        {"translation_sha256": "0" * 64},
    ]:
        with pytest.raises(ValueError):
            apply_human_reviews(data, [{**review, **change}])
    with pytest.raises(ValueError):
        apply_human_reviews(data, [review, review])
    with pytest.raises(ValueError):
        apply_human_reviews(data, [{**review, "id": "unrelated"}])


def test_cache_persists_without_provider_reexecution(tmp_path):
    class Provider:
        identity = "fake:1"
        method = "test"
        calls = 0

        def translate(self, text, target, **kw):
            self.calls += 1
            return "神经元恢复。"

    p = Provider()
    first = TranslationEngine(p, TranslationCache(tmp_path / "cache")).translate(
        "Neurons recover."
    )
    second = TranslationEngine(p, TranslationCache(tmp_path / "cache")).translate(
        "Neurons recover."
    )
    assert p.calls == 1 and first == second


def test_api_failure_is_pending_and_secrets_do_not_escape(monkeypatch):
    import requests

    def broken(*args, **kwargs):
        raise requests.ConnectionError("SECRET_RESPONSE")

    monkeypatch.setattr("translation_providers.requests.post", broken)
    p = CompatibleAPIProvider(
        base_url="http://localhost:11434/v1", model="m", model_version="1"
    )
    r = TranslationEngine(p).translate("Neurons recover.")
    assert r.zh_status == "pending" and "SECRET_RESPONSE" not in json.dumps(asdict(r))
    with pytest.raises(TranslationUnavailable):
        p.translate("text", "zh-CN")
    with pytest.raises(ValueError):
        CompatibleAPIProvider(base_url="https://host", model="m", model_version="")


def test_missing_config_bad_glossary_and_unsupported_language(tmp_path, monkeypatch):
    assert (
        TranslationEngine.configured(tmp_path / "missing.yaml")
        .translate("Original text.")
        .zh_status
        == "pending"
    )
    assert (
        "unsupported_or_unknown_source_language"
        in TranslationEngine().translate("مرحبا").issues
    )
    import translation_engine

    original = translation_engine.ScientificGlossary

    def broken_file(*args, **kwargs):
        if args:
            raise ValueError("corrupt optional glossary")
        return original(**kwargs)

    monkeypatch.setattr(translation_engine, "ScientificGlossary", broken_file)
    result = TranslationEngine.configured().translate("Neurons recover.")
    assert result.zh_status == "pending" and result.en_text == result.original_text


def test_gallery_enrichment_does_not_mutate_source_records(tmp_path):
    manifest = {
        "metadata": {
            "doi": "10.1234/test",
            "title": "Neurons recover.",
            "source_version": "published_in_pmc",
            "selected_version": "PMC123456.1",
            "pmcid": "PMC123456",
            "is_manuscript": False,
        },
        "figures": [
            {
                "id": "F1",
                "label": "Fig. 1",
                "category": "main",
                "caption": "(a) Original caption; n = 6.",
                "references": [],
                "images": [],
                "status": "missing",
            }
        ],
    }
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps(manifest), encoding="utf8")
    before = p.read_bytes()
    data = generate([(p, None)], tmp_path / "output", "研究 / Research")
    assert p.read_bytes() == before
    a = data["articles"][0]
    assert a["title"] == manifest["metadata"]["title"]
    assert a["figures"][0]["record"]["caption"] == manifest["figures"][0]["caption"]
    assert (
        a["figures"][0]["bilingual"]["caption"]["en_text"]
        == manifest["figures"][0]["caption"]
    )
    assert a["figures"][0]["bilingual"]["caption"]["zh_status"] == "pending"
