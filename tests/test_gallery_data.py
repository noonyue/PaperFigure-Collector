import json

from gallery_data import discover, read_source


def test_legacy_roles_and_standalone_ga_are_separate(tmp_path):
    path = tmp_path / "manifest.json"
    data = {
        "metadata": {"doi": "10.1234/demo", "source_version": "published_in_pmc", "selected_version": "PMC123.1"},
        "figures": [{"id": "f1", "category": "main", "label": "Figure 1"},
                    {"id": "ed1", "category": "extended_data", "label": "Extended Data Fig. 1"},
                    {"id": "s1", "category": "supplementary", "label": "Fig. S1"}],
        "graphical_abstract": {"status": "not_found_in_source", "records": []},
    }
    path.write_text(json.dumps(data), encoding="utf8")
    standalone = tmp_path / "graphical_abstract.json"
    standalone.write_text(json.dumps({"doi": "10.1234/demo", "status": "candidate_needs_review"}), encoding="utf8")
    assert discover([tmp_path]) == [path]
    source = read_source(path)
    assert source.inventory.revision.version_kind == "published"
    assert [item.category for item in source.inventory.figures] == ["main", "extended_data", "supplementary"]
    assert read_source(standalone).ga["status"] == "candidate_needs_review"
    native = tmp_path / "native.inventory.json"
    native.write_text(json.dumps({**source.inventory.to_dict(),
                                 "graphical_abstract": {"status": "candidate_needs_review"}}), encoding="utf8")
    assert read_source(native).ga["status"] == "candidate_needs_review"
