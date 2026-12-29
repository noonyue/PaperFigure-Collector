"""Register and verify local source attachments."""
from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.parse import urlsplit

from lxml import etree

from records import ArticleRevision, AttachmentRecord, stable_id

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".svg", ".eps", ".emf", ".wmf"}
XLINK = "{http://www.w3.org/1999/xlink}href"


def xml_root(raw: bytes):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    return etree.fromstring(raw, parser)


def attachment_references(raw: bytes) -> list[dict]:
    """Return explicit JATS supplementary groups and their declared resources."""
    output = []
    for group in xml_root(raw).xpath("//*[local-name()='supplementary-material']"):
        label = group.xpath("./*[local-name()='label']/text()")
        caption = group.xpath("./*[local-name()='caption']")
        nodes = [group, *group.xpath(".//*[local-name()='media' or local-name()='graphic' or local-name()='ext-link']")]
        for ref in dict.fromkeys(node.get(XLINK) or node.get("href") for node in nodes):
            if ref:
                output.append({"reference": ref, "id": group.get("id"), "label": " ".join(label),
                               "caption": " ".join(" ".join(caption[0].itertext()).split()) if caption else ""})
    return output


def register(revision: ArticleRevision, path: Path, *, max_bytes: int,
             source_url: str | None = None, expected_sha256: str | None = None,
             license_ref: str | None = None, access_basis: str | None = None) -> tuple[AttachmentRecord, bytes]:
    if not path.is_file() or path.stat().st_size > max_bytes:
        raise ValueError("Attachment unavailable or above input size limit")
    with path.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("Attachment exceeds input size limit")
    digest = hashlib.sha256(data).hexdigest()
    identity = stable_id("attachment", revision.revision_id, source_url or path.name, digest)
    if source_url:
        address = urlsplit(source_url)
        if address.scheme != "https" or not address.hostname or address.username or address.password:
            raise ValueError("Attachment source URL must be an HTTPS evidence URL")
    if expected_sha256 and digest != expected_sha256.casefold():
        raise ValueError("Attachment SHA-256 mismatch")
    return AttachmentRecord(identity, revision.revision_id, path.name, path.suffix.lower().lstrip("."),
                            source_url, "supplementary_material", len(data), digest, license_ref,
                            access_basis, "registered"), data
