import io
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from archive_extractor import Budget, Limits
from supplementary_extractor import objects


def archive(*rows):
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as file:
        for name, data in rows:
            file.writestr(name, data)
    return output.getvalue()


def test_zip_uses_bounded_in_memory_read():
    assert Budget(Limits()).read(archive(("docs/image.eps", b"eps"))) == {"docs/image.eps": b"eps"}


@pytest.mark.parametrize("filename", ["../bad.png", "/bad.png", "drive:bad.png", "COM9.txt", "path\\bad.txt"])
def test_unsafe_zip_names_are_rejected(filename):
    with pytest.raises(ValueError, match="Unsafe"):
        raw = archive((filename.replace(chr(92), "/"), b"sample"))
        raw = raw.replace(filename.replace(chr(92), "/").encode(), filename.encode())
        Budget(Limits()).read(raw)


def test_zip_links_case_duplicates_and_ratio_are_rejected():
    symlink = ZipInfo("link")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError, match="link"):
        Budget(Limits()).read(archive((symlink, b"image.png")))
    with pytest.raises(ValueError, match="Duplicate"):
        Budget(Limits()).read(archive(("A.png", b"a"), ("a.png", b"b")))
    with pytest.raises(ValueError, match="ratio"):
        Budget(Limits(ratio=2)).read(archive(("sample.txt", b"A"*1024)))


def test_zip_depth_and_total_limits_apply_across_nested_members():
    source = archive(("inside.zip", archive(("image.eps", b"abc"))))
    result = list(objects("root.zip", source, Budget(Limits(depth=0))))
    assert result[0]["method"] == "parse_error"
    assert "nesting" in result[0]["error"]
    result = list(objects("root.zip", source, Budget(Limits(depth=1))))
    assert result[0]["member_chain"] == ["inside.zip", "image.eps"]
    with pytest.raises(ValueError, match="total"):
        Budget(Limits(total_bytes=2)).read(archive(("test", b"123")))
