import pytest
from scientific_glossary import ScientificGlossary, encode_translation


def test_equivalent_panel_typography_restores_source_literal():
    g = ScientificGlossary()
    _, tokens = g.protect("( A – F ) Cells; (X and Y) analysis; n = 6.", "zh-CN")
    raw = "（A-F）细胞；（X 和 Y）分析；n=6。"
    result = g.restore(encode_translation(raw, tokens), tokens)
    assert "( A – F )" in result and "(X and Y)" in result and "n = 6" in result


def test_raw_translated_panel_reordering_still_rejected():
    g = ScientificGlossary()
    _, tokens = g.protect("(a) Cells with dose 1. (b) Cells with dose 2.", "zh-CN")
    with pytest.raises(ValueError):
        g.restore(
            encode_translation("(b) 剂量 2 细胞。(a) 剂量 1 细胞。", tokens), tokens
        )


def test_panel_assignment_respects_source_order_among_repeated_letters():
    g = ScientificGlossary()
    _, tokens = g.protect("a, dose 2 h. (b) cells. b, values of a.", "zh-CN")
    result = g.restore(
        encode_translation("a，剂量 2 h。(b) 细胞。b，a 的数值。", tokens), tokens
    )
    assert "a" in result and "b" in result
