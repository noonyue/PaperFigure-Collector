from scientific_glossary import ScientificGlossary, encode_translation


def test_genus_followed_by_english_prose_is_not_a_species():
    g = ScientificGlossary()
    _, tokens = g.protect(
        "Drosophila brains show signals. Drosophila are active. Drosophila melanogaster.",
        "zh-CN",
    )
    assert "Drosophila brains" not in [t.original for t in tokens]
    assert "Drosophila are" not in [t.original for t in tokens]
    assert "Drosophila melanogaster" in [t.original for t in tokens]


def test_panel_letter_does_not_steal_an_alphanumeric_reference():
    g = ScientificGlossary()
    raw = "Fig. 3b. a, first sample; b, second sample."
    _, tokens = g.protect(raw, "zh-CN")
    zh = "图 3b。a，第一组样本；b，第二组样本。"
    assert g.restore(encode_translation(zh, tokens), tokens) == zh
