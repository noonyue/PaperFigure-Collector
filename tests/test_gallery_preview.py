from hashlib import sha256

import pymupdf
import pytest
from PIL import Image

from gallery_preview import PreviewCache
from records import AssetRendition


@pytest.mark.parametrize("suffix", ["tiff", "pdf", "eps", "emf"])
def test_preview_exact_bytes_and_safe_fallback(tmp_path, suffix):
    source = tmp_path/f"研究 版#2.{suffix}"
    if suffix == "pdf":
        with pymupdf.open() as doc:
            doc.new_page().insert_text((30, 40), "Archived page")
            doc.save(source)
    elif suffix == "tiff":
        Image.new("RGB", (1000, 700)).save(source)
    else:
        source.write_bytes(b"unsupported image")
    raw = source.read_bytes()
    record = AssetRendition("a", "f", file_path=source.name, sha256=sha256(raw).hexdigest())
    root = tmp_path/"gallery"
    cache = PreviewCache(root)
    status = cache.prepare(record, tmp_path)
    assert status["verified"]
    assert source.read_bytes() == (root/status["original"]).read_bytes() == raw
    assert cache.prepare(record, tmp_path) == status
    assert len(list((root/"assets/originals").iterdir())) == 1
    if suffix in {"tiff", "pdf"}:
        with Image.open(root/status["preview"]) as preview:
            assert max(preview.size) <= 600
        assert status["preview_kind"] == "generated_preview"
    else:
        assert status["reason"] == "preview_unavailable"
