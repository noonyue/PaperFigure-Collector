from records import AttachmentRecord
from rights import attachment_rights, permits


def test_even_licensed_attachment_does_not_confer_third_party_or_derivative_grants():
    attachment = AttachmentRecord("att", "rev", license_ref="CC BY 4.0",
                                  source_url="https://example.org/published.pdf")
    decision = attachment_rights("fig", "rend", attachment, article_license="CC BY 4.0",
                                 third_party=True, derived=True)
    assert decision.third_party is True
    assert decision.asset_license is None
    assert decision.restrictions
    assert set(decision.permissions.values()) == {"unknown"}
    assert not permits(decision, "F", enable_external_export=True, adapted=True)
    assert not permits(decision, "G", enable_external_export=True)
