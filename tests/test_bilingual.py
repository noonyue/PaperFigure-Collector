"""Source integrity, scientific tokens and non-blocking bilingual translation."""

from dataclasses import asdict
from hashlib import sha256
import json
import pytest
from bilingual_text import BilingualText, detect_language
from translation_engine import TranslationEngine
from translation_cache import TranslationCache
from scientific_glossary import ScientificGlossary
from translation_providers import FileProvider, UnavailableProvider


class Fake:
    identity = "test-translator:1"
    method = "machine"

    def __init__(self):
        self.calls = 0

    def translate(self, text, target, **context):
        self.calls += 1
        return (
            text.replace("神经元恢复", "Neurons recover")
            if target == "en"
            else text.replace("Neurons recover", "神经元恢复")
        )


def engine(tmp_path, provider=None, glossary=None):
    return TranslationEngine(
        provider or Fake(),
        TranslationCache(tmp_path / "cache.sqlite"),
        glossary or ScientificGlossary(),
    )


def test_schema_and_exact_original():
    raw = "Neurons recover.\n\n(a) n = 6; P < 0.05."
    r = BilingualText.original(raw)
    assert r.original_text == raw and r.en_text == raw
    assert r.source_sha256 == sha256(raw.encode()).hexdigest()
    assert BilingualText.from_dict(asdict(r)) == r
    with pytest.raises(ValueError):
        BilingualText.from_dict({**asdict(r), "source_sha256": "a" * 64})
    with pytest.raises(ValueError):
        BilingualText.from_dict({**asdict(r), "zh_status": "human_reviewed"})


@pytest.mark.parametrize(
    "text,lang",
    [
        ("神经元中的 DRP1 表达", "zh-CN"),
        ("Neurons recover.", "en"),
        ("", "und"),
        ("线粒体分裂。\n\nMitochondrial fission.", "mul"),
    ],
)
def test_language_detection(text, lang):
    assert detect_language(text) == lang


def test_english_translation_and_cache(tmp_path):
    p = Fake()
    e = engine(tmp_path, p)
    r = e.translate("Neurons recover.")
    assert r.zh_text == "神经元恢复." and r.en_text == "Neurons recover."
    assert r.zh_status == "machine_translated" and r.en_status == "source_original"
    assert r.reviewed_at is None and r.translated_at
    assert e.translate("Neurons recover.").zh_text == r.zh_text and p.calls == 1
    e.translate("Neurons recover. Changed.")
    assert p.calls == 2


def test_chinese_translation(tmp_path):
    r = engine(tmp_path).translate("神经元恢复.")
    assert r.zh_text == r.original_text and r.zh_status == "source_original"
    assert r.en_text == "Neurons recover." and r.en_status == "machine_translated"


def test_bilingual_original(tmp_path):
    raw = "线粒体分裂。\n\nMitochondrial fission."
    r = engine(tmp_path).translate(raw)
    assert r.original_text == raw and r.source_language == "mul"
    assert r.en_text == "Mitochondrial fission." and r.zh_text == "线粒体分裂。"
    assert r.zh_status == r.en_status == "source_original"


def test_protection_paragraphs_and_order(tmp_path):
    text = "(a) Neurons recover with DRP1 in Homo sapiens, 10 μM rotenone.\n\n(b) n = 6; P < 0.05; [1–3]; α + β."
    r = engine(tmp_path).translate(text)
    assert r.zh_status == "machine_translated"
    for x in [
        "(a)",
        "(b)",
        "DRP1",
        "Homo sapiens",
        "10 μM",
        "rotenone",
        "n = 6",
        "P < 0.05",
        "[1–3]",
        "α",
        "β",
        "+",
    ]:
        assert x in r.zh_text
    assert r.zh_text.count("\n\n") == 1 and r.original_text == text


def test_dropped_protected_tokens_are_pending(tmp_path):
    class Bad(Fake):
        def translate(self, text, target, **kw):
            return "神经元恢复."

    r = engine(tmp_path, Bad()).translate("(a) Neurons recover; n = 6.")
    assert r.zh_status == "pending" and r.zh_text is None and r.issues


def test_failure_keeps_source(tmp_path):
    r = engine(tmp_path, UnavailableProvider()).translate("Neurons recover.")
    assert r.zh_status == "pending" and r.en_text == r.original_text and r.issues


def test_glossary_edit_and_model_version_invalidate_cache(tmp_path):
    p = Fake()
    engine(tmp_path, p).translate("Neurons recover.")
    engine(tmp_path, p, ScientificGlossary(version="2")).translate("Neurons recover.")
    p.identity = "test-translator:2"
    engine(tmp_path, p).translate("Neurons recover.")
    assert p.calls == 3


def test_file_provider_preserves_real_translation(tmp_path):
    raw = "(a) Neurons recover; n = 6."
    path = tmp_path / "translations.json"
    path.write_text(
        json.dumps(
            {
                "translator_or_model": "offline-fixture:1",
                "translations": [
                    {
                        "original_text": raw,
                        "target_language": "zh-CN",
                        "translated_text": "(a) 神经元恢复；n = 6.",
                    }
                ],
            }
        ),
        encoding="utf8",
    )
    r = engine(tmp_path, FileProvider(path)).translate(raw)
    assert (
        r.zh_status == "machine_translated"
        and r.zh_text == "(a) 神经元恢复；n = 6."
        and r.reviewed_at is None
    )


def test_empty_and_modified_original(tmp_path):
    e = engine(tmp_path)
    r = e.translate("")
    assert r.zh_status == r.en_status == "not_applicable"
    first = e.translate("Neurons recover.")
    r = e.translate("Neurons recover. New.", existing=asdict(first))
    assert r.original_text.endswith("New.") and r.source_sha256 != first.source_sha256
