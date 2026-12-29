from scientific_glossary import ScientificGlossary, encode_translation


def test_possessive_is_not_a_panel():
    _, tokens = ScientificGlossary().protect(
        "Disorders including Parkinson's. Neurons recover.", "zh-CN"
    )
    assert "s" not in [t.original for t in tokens]


def test_plain_gene_not_matched_inside_prefixed_isoform():
    g = ScientificGlossary()
    raw = "RCAN1.1L, mtRCAN1.1L and ATF2."
    masked, tokens = g.protect(raw, "zh-CN")
    translated = "RCAN1.1L、mtRCAN1.1L 以及 ATF2。"
    assert (
        g.restore(encode_translation(translated, tokens, source_text=raw), tokens)
        == translated
    )
