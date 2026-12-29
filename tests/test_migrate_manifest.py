import json
import subprocess
import sys
from pathlib import Path

import pytest

from inventory import Inventory
from migrate_manifest import migrate, migrate_file

ROOT = Path(__file__).resolve().parents[1]
DOI = "10.1234/article"


def legacy(version="published_in_pmc"):
    return {
        "metadata": {"doi": DOI, "pmcid": "PMC123", "selected_version": "PMC123.1",
                     "source_version": version, "license_code": "CC BY"},
        "vor_audit": {"status": "partial", "extra_fields": ["preserved"]},
        "figures": [
            {"id": "fig1", "category": "main", "caption": "exact caption\noriginal", "label": "Fig. 1",
             "images": [{"file": "main/fig.png", "status": "downloaded", "sha256": "0" * 64}]},
            {"id": "ed1", "category": "extended_data", "label": "Extended Data Fig. 1", "third_party": True},
            {"id": "fig1a", "category": "main", "label": "Fig. 1A", "panel_id": "a", "group_id": "fig1"},
        ],
        "graphical_abstract": {"status": "downloaded", "records": [
            {"id": "ga1", "edition": "web_only", "owner": "graphical_abstract", "status": "downloaded",
             "asset": {"file": "ga.webp", "sha256": "1" * 64, "format": "WEBP"}}
        ]},
    }


def test_published_and_author_manuscript_are_distinct_even_with_same_doi():
    original = migrate(legacy(), "a")
    manuscript = migrate(legacy("author_manuscript"), "b")
    assert original.revision.doi == manuscript.revision.doi
    assert original.revision.revision_id != manuscript.revision.revision_id
    assert original.revision.version_kind == "published"
    assert manuscript.revision.version_kind == "author_manuscript"
    origin = migrate({"metadata": {"doi": DOI}, "figures": []}, "other archive")
    assert origin.revision.version_kind == "unknown"
    assert not origin.revision.version_verified


def test_both_cli_and_repeatable_lossless_migration(tmp_path):
    original = tmp_path / "manifest.json"
    source = legacy()
    original.write_text(json.dumps(source), encoding="utf-8")
    original_bytes = original.read_bytes()
    output = tmp_path / "new"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "migrate_manifest.py"), "--manifest", str(original),
         "--output-dir", str(output)], capture_output=True, text=True, check=True,
    )
    target = Path(result.stdout.strip())
    before = target.read_bytes()
    assert migrate_file(original, output) == target
    assert target.read_bytes() == before
    assert original.read_bytes() == original_bytes
    data = json.loads(before)
    assert data["legacy_manifest"] == source
    inventory = Inventory.from_dict(data)
    assert len(inventory.figures) == 4
    assert inventory.assets[0].sha256 == "0" * 64
    assert inventory.assets[0].file_path == "main/fig.png"
    assert inventory.assets[0].format is None
    assert inventory.figures[0].caption == "exact caption\noriginal"
    assert inventory.figures[2].parent_figure_id == inventory.figures[0].figure_id
    assert inventory.figures[3].category == "graphical_abstract"
    assert inventory.assets[-1].edition == "web_only"
    assert inventory.rights[1].third_party is True
    assert all(value == "unknown" for value in inventory.rights[1].permissions.values())
    with pytest.raises(ValueError, match="separate output"):
        migrate_file(original, tmp_path)


def test_duplicate_ga_projection_keeps_richer_metadata():
    raw = legacy()
    ga = raw["graphical_abstract"]["records"][0]
    image = {**ga["asset"], "edition": "web_only"}
    raw["figures"].append({"id": "ga1", "label": "Graphical Abstract",
                           "category": "graphical_abstract", "images": [image]})
    migrated = migrate(raw, "sha")
    assert len([row for row in migrated.figures if row.category == "graphical_abstract"]) == 1
    assert len(migrated.assets) == 2
