import pytest
from scientific_glossary import ScientificGlossary,encode_translation

@pytest.mark.parametrize("source,wrong",[
 ("A-B, Control neurons. C-D, Treated neurons.","C-D，对照神经元。A-B，处理神经元。另见 C-D。"),
 ("a, Control neurons. b, Treated neurons.","b、对照神经元。a、处理神经元。另见 b。"),
])
def test_extra_range_or_chinese_heading_cannot_rescue_reordering(source,wrong):
    g=ScientificGlossary();_,tokens=g.protect(source,"zh-CN")
    with pytest.raises(ValueError):g.restore(encode_translation(wrong,tokens),tokens)

def test_dot_isoform_symbol_remains_whole():
    g=ScientificGlossary();_,tokens=g.protect("RCAN1.1L and ATF2 promote changes.","zh-CN")
    assert "RCAN1.1L" in [t.original for t in tokens]
