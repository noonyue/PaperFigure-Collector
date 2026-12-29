from gallery_index import rights_view
from records import RightsDecision, USES


def test_article_license_does_not_become_asset_grant():
    view = rights_view(None, "CC BY")
    assert view["article_license"] == "CC BY"
    assert "asset_license" not in view
    assert view["permissions"] == dict.fromkeys(USES, "unknown")
    assert view["permissions_unknown"]
    assert not view["public_export_enabled"]


def test_even_reviewed_allowance_leaves_public_export_disabled():
    decision = RightsDecision("f", permissions=dict.fromkeys(USES, "allowed"), third_party=False,
                              evidence_url="https://example.org/rights", observed_at="2026-11-17",
                              decision_reason="Recorded grant")
    view = rights_view(decision, None)
    assert view["internal_display_allowed"]
    assert not view["public_export_enabled"]
