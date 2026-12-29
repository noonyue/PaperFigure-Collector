import json
from pathlib import Path
import pytest
from scientific_glossary import ScientificGlossary, encode_translation
from gallery_generator import generate
from gallery_translate import complete_gallery
from translation_engine import TranslationEngine


def test_extra_panel_cannot_rescue_wrong_order():
    g = ScientificGlossary()
    _, tokens = g.protect("(a) Control neurons. (b) Treated neurons.", "zh-CN")
    with pytest.raises(ValueError):
        g.restore(
            encode_translation("(b) 对照神经元。(a) 处理神经元。另见 (b)。", tokens),
            tokens,
        )


def test_failed_second_replace_restores_original_pair(tmp_path, monkeypatch):
    folder = tmp_path / "gallery"
    generate([], folder, "Neurons recover.")
    before = {p: (folder / p).read_bytes() for p in ["gallery_data.json", "index.html"]}

    class P:
        identity = "safe:1"
        method = "test"

        def translate(self, *args, **kw):
            return "神经元恢复。"

    import gallery_translate

    original = gallery_translate.os.replace

    def fail_index(source, target):
        if Path(target).name == "index.html":
            raise PermissionError("locked index")
        return original(source, target)

    monkeypatch.setattr(gallery_translate.os, "replace", fail_index)
    with pytest.raises(PermissionError):
        complete_gallery(folder, TranslationEngine(P()))
    assert all((folder / name).read_bytes() == raw for name, raw in before.items())
