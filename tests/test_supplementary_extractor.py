import json
import subprocess
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from PIL import Image

from records import ArticleRevision, SCHEMA_VERSION, stable_id

ROOT = Path(__file__).resolve().parents[1]


def test_cli_extracts_and_reuses_independent_audit(tmp_path):
    image = tmp_path / "image.png"
    Image.new("RGB", (5, 5)).save(image)
    jats = tmp_path / "article.xml"
    jats.write_bytes(b'<article><supplementary-material href="image.png"><label>Figure S1</label><caption>Evidence.</caption></supplementary-material></article>')
    url = "https://example.org/figure-index"
    revision = ArticleRevision("version", "published", "10.1234/supplement",
                               xml_sha256=sha256(jats.read_bytes()).hexdigest(), version_verified=True)
    attachment_id = stable_id("attachment", revision.revision_id, image.name,
                              sha256(image.read_bytes()).hexdigest())
    rev_path = tmp_path/"revision.json"
    rev_path.write_text(json.dumps(asdict(revision)), encoding="utf8")
    index = tmp_path/"reference.json"
    index.write_text(json.dumps({
        "schema_version": SCHEMA_VERSION,
        "articles": [{
            "doi": revision.doi, "revision": asdict(revision),
            "source": {"kind": "publisher_page", "url": url, "checked_on": "2026-11-17"},
            "scope": {"supplementary": {"status": "complete", "locator": "Supporting figures", "evidence_url": url}},
            "figures": [{"expected_id": "s1", "category": "supplementary", "label": "Figure S1",
                         "locator": "Supporting figures", "evidence_url": url, "attachment_id": attachment_id}],
        }],
    }), encoding="utf8")
    command = [sys.executable, str(ROOT/"scripts/supplementary_extractor.py"),
               "--revision", str(rev_path), "--attachment", str(image), "--output", str(tmp_path/"output"),
               "--jats", str(jats), "--expected-index", str(index)]
    first = json.loads(subprocess.check_output(command, text=True))
    report = json.loads(Path(first["audit"]).read_text(encoding="utf8"))
    assert report["rows"][0]["status"] == "matched"
    assert report["categories"]["supplementary"]["scope"]["status"] == "partial"
    inventory = Path(first["inventory"])
    before = inventory.read_bytes()
    assert json.loads(subprocess.check_output(command, text=True)) == first
    assert inventory.read_bytes() == before
