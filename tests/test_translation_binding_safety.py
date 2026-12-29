"""Reject stale source companions and preserve the gallery on report failures."""

import json
from pathlib import Path

import pytest
from bilingual_text import BilingualText
from gallery_generator import generate
from gallery_translate import complete_gallery
from translation_engine import TranslationEngine
from translation_providers import UnavailableProvider


@pytest.mark.parametrize("field", ["title", "abstract", "caption"])
def test_stale_source_binding_rejected_before_writing(tmp_path, field):
    folder = tmp_path / "gallery"
    generate([], folder, "Neurons recover.")
    path = folder / "gallery_data.json"
    data = json.loads(path.read_text(encoding="utf8"))
    source = "Old neurons recover."
    companion = BilingualText.original(source).to_dict()
    article = {
        "title": source,
        "abstract": source,
        "bilingual": {"title": companion, "abstract": companion},
        "figures": [],
    }
    if field == "caption":
        article["figures"] = [
            {
                "record": {"caption": "Changed neurons recover."},
                "bilingual": {"caption": companion},
            }
        ]
    else:
        article[field] = "Changed neurons recover."
    data["articles"] = [article]
    path.write_text(json.dumps(data), encoding="utf8")
    before = {
        name: (folder / name).read_bytes()
        for name in ("gallery_data.json", "index.html")
    }
    with pytest.raises(ValueError, match="source binding mismatch"):
        complete_gallery(folder, TranslationEngine(UnavailableProvider()))
    assert all((folder / name).read_bytes() == raw for name, raw in before.items())
    assert not (folder / "translation_completion.json").exists()


def test_report_replace_failure_restores_gallery_and_existing_report(
    tmp_path, monkeypatch
):
    folder = tmp_path / "gallery"
    generate([], folder, "Neurons recover.")
    report = folder / "translation_completion.json"
    report.write_bytes(b"ORIGINAL REPORT")
    before = {
        name: (folder / name).read_bytes()
        for name in ("gallery_data.json", "index.html", report.name)
    }
    import gallery_translate

    replace = gallery_translate.os.replace

    def fail_report(source, target):
        if Path(target).name == report.name:
            raise PermissionError("locked report")
        return replace(source, target)

    monkeypatch.setattr(gallery_translate.os, "replace", fail_report)
    with pytest.raises(PermissionError):
        complete_gallery(folder, TranslationEngine(UnavailableProvider()))
    assert all((folder / name).read_bytes() == raw for name, raw in before.items())
