import pytest

from records import ArticleRevision, AssetRendition, FigureRecord, RightsDecision


def test_record_vocabularies():
    with pytest.raises(ValueError):
        ArticleRevision("revision", "accepted", version_verified=True)
    with pytest.raises(ValueError):
        ArticleRevision("revision", version_verified=True)
    with pytest.raises(ValueError):
        FigureRecord("figure", "revision", "cover")
    with pytest.raises(ValueError):
        AssetRendition("file", "figure", edition="unknown")
    with pytest.raises(ValueError):
        RightsDecision("figure", permissions={"A": "allowed"})
