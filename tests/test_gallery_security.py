import json

import pytest

from gallery_data import doi_link, safe_url
from gallery_generator import embed_json, render
from gallery_preview import resolve_media


@pytest.mark.parametrize("name", ["../outside.png", r"..\outside.png", "C:\\tmp\\asset.png", r"\\host\share\a.png", "x.png:alternate"])
def test_path_escape_is_rejected(tmp_path, name):
    with pytest.raises(ValueError):
        resolve_media(tmp_path, name)


def test_embedded_caption_cannot_close_data_or_inject_markup():
    quote = "</script><img src=x onerror=alert(1)> & 中文"
    assert json.loads(embed_json({"caption": quote}))["caption"] == quote
    assert "</script>" not in embed_json({"caption": quote})
    assert "<img" not in render({"title": quote})
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("https://user@example.org/file") is None
    assert doi_link("10.1234/x#y").endswith("x%23y")
