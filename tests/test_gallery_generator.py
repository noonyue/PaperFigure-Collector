import json

import pytest

from gallery_generator import generate


def test_empty_gallery_is_file_safe_and_non_overwriting(tmp_path):
    output = tmp_path/"图片 # 图库"
    result = generate([], output, "离线 & 研究")
    text = (output/"index.html").read_text(encoding="utf8")
    assert 'type="application/json"' in text
    assert "离线 &amp; 研究" in text
    assert 'src="assets/gallery.js"' in text
    assert (output/"gallery_report.md").is_file()
    assert result["stats"]["papers"] == 0
    assert json.loads((output/"selection.json").read_bytes())["items"] == []
    with pytest.raises(ValueError, match="new gallery"):
        generate([], output, "Second")
