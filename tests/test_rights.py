from records import RightsDecision, USES
from rights import permits

EVIDENCE = {
    "evidence_url": "https://example.org/figure-permission",
    "observed_at": "2026-11-17",
    "decision_reason": "Scoped figure permission reviewed",
}


def test_article_license_and_technical_access_create_no_automatic_permissions():
    decision = RightsDecision("fig1", article_license="CC BY", access_basis="OA HTTP 200")
    assert all(not permits(decision, use, enable_external_export=True) for use in USES)
    assert all(not permits(None, use) for use in USES)


def test_third_party_does_not_inherit_article_cc_by():
    permissions = dict.fromkeys(USES, "allowed")
    decision = RightsDecision("fig1", article_license="CC BY", third_party=True,
                              permissions=permissions, **EVIDENCE)
    assert permits(decision, "A")
    assert not permits(decision, "F", enable_external_export=True)


def test_external_and_adapted_public_use_are_separately_gated():
    permissions = dict.fromkeys(USES, "unknown") | {"F": "allowed", "G": "restricted"}
    decision = RightsDecision("fig1", asset_license="https://creativecommons.org/licenses/by-nc-nd/4.0/",
                              third_party=True, permissions=permissions, **EVIDENCE)
    assert permits(decision, "F", enable_external_export=True)
    assert not permits(decision, "F")
    assert not permits(decision, "F", enable_external_export=True, adapted=True)
    assert not permits(decision, "G", enable_external_export=True)
