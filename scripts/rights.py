"""Apply recorded, purpose-specific decisions without deriving grants from access."""
from __future__ import annotations

import re

from records import AttachmentRecord, RightsDecision, USES
from vor_audit import is_evidence_url


def permits(decision: RightsDecision | None, use: str, *,
            enable_external_export: bool = False, adapted: bool = False) -> bool:
    if use not in USES:
        raise ValueError(f"Unknown use: {use}")
    if (decision is None or decision.permissions.get(use) != "allowed"
            or not is_evidence_url(decision.evidence_url)
            or not decision.observed_at or not decision.decision_reason):
        return False
    if use in {"F", "G"}:
        if not enable_external_export:
            return False
        if decision.third_party is not False and not decision.asset_license:
            return False
        if adapted:
            license_name = decision.asset_license or decision.article_license or ""
            if re.search(r"\b(?:nd|noderivatives)\b", license_name, re.I):
                return False
    return True


def attachment_rights(figure_id: str, asset_id: str, attachment: AttachmentRecord, *,
                      article_license: str | None = None, third_party: bool | None = None,
                      derived: bool = False) -> RightsDecision:
    """Record contributing license evidence without inheriting a use grant."""
    return RightsDecision(
        figure_id, asset_id=asset_id, article_license=article_license, third_party=third_party,
        access_basis=attachment.access_basis, evidence_url=attachment.source_url,
        restrictions=("Derived from attachment; original rights continue to apply",) if derived else (),
        decision_reason="Attachment license is source evidence, pending independent asset-level review",
    )
