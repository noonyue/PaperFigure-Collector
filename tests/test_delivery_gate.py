"""Regression cases for metadata-only and untranslated final delivery."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import pytest
from PIL import Image
from bilingual_text import BilingualText
from delivery_gate import digest, inspect_gallery, pending_batch, snapshot
from figure_workflow import finalize_gallery


def translated(source, zh):
    item = BilingualText.original(source).to_dict()
    item.update(zh_text=zh, zh_status="machine_translated")
    return item


@pytest.fixture
def gallery(tmp_path):
    folder = tmp_path / "gallery"
    (folder / "assets").mkdir(parents=True)
    image = folder / "assets/figure.png"
    Image.new("RGB", (30, 20), "red").save(image)
    for name in ("gallery.js", "gallery.css", "bilingual.js", "bilingual.css"):
        (folder / "assets" / name).write_text("/* local */")
    (folder / "index.html").write_text("<html>offline fixture</html>")
    data = {
        "title": "Research gallery",
        "errors": [],
        "bilingual": {"title": translated("Research gallery", "科研图库")},
        "articles": [
            {
                "title": "Neurons recover.",
                "abstract": "Mitochondria recover.",
                "collection_reason": None,
                "revision": {"doi": "10.1234/test"},
                "bilingual": {
                    "title": translated("Neurons recover.", "神经元恢复。"),
                    "abstract": translated("Mitochondria recover.", "线粒体恢复。"),
                },
                "figures": [
                    {
                        "record": {
                            "title": "Figure 1",
                            "caption": "Neurons recover.",
                            "category": "main",
                        },
                        "bilingual": {
                            "title": translated("Figure 1", "图 1"),
                            "caption": translated("Neurons recover.", "神经元恢复。"),
                        },
                        "assets": [
                            {
                                "key": "asset-1",
                                "verified": True,
                                "original": "assets/figure.png",
                                "preview": "assets/figure.png",
                                "enlarge": "assets/figure.png",
                                "record": {
                                    "sha256": digest(image),
                                    "status": "downloaded",
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }
    save(folder, data)
    return folder, data


def save(folder, data):
    (folder / "gallery_data.json").write_text(json.dumps(data), encoding="utf8")
    (folder / "index.html").write_text(
        '<html><script id="gallery-data" type="application/json">'
        + json.dumps(data)
        + "</script></html>",
        encoding="utf8",
    )


def browser_report(folder):
    static = inspect_gallery(folder)
    path = folder / "browser.json"
    path.write_text(
        json.dumps(
            {
                "passed": True,
                "snapshot": snapshot(folder),
                "media_hashes": static["media_hashes"],
            }
        )
    )
    return path


def test_ready_requires_real_images_and_current_browser_evidence(gallery):
    folder, _ = gallery
    assert not inspect_gallery(folder)["ready"]
    result = inspect_gallery(folder, browser_report=browser_report(folder))
    assert result["ready"] and result["verified_viewable_assets"] == 1


def test_metadata_only_report_never_ready(gallery):
    folder, data = gallery
    data["articles"][0]["figures"] = []
    data["articles"][0]["collection_reason"] = "No public source."
    data["articles"][0]["bilingual"]["collection_reason"] = translated(
        "No public source.", "没有公开来源。"
    )
    save(folder, data)
    result = inspect_gallery(folder, browser_report=browser_report(folder))
    assert not result["ready"] and "no_viewable_figures" in result["problems"]


@pytest.mark.parametrize(
    "failure",
    [
        "pending",
        "english_copy",
        "missing_companion",
        "empty_companion",
        "partial_companion",
        "source_changed",
    ],
)
def test_untranslated_or_stale_source_never_ready(gallery, failure):
    folder, data = gallery
    figure = data["articles"][0]["figures"][0]
    if failure == "pending":
        figure["bilingual"]["caption"] = BilingualText.original(
            "Neurons recover."
        ).to_dict()
    elif failure == "english_copy":
        figure["bilingual"]["caption"]["zh_text"] = "Neurons recover."
    elif failure == "missing_companion":
        del figure["bilingual"]["caption"]
    elif failure == "empty_companion":
        figure["bilingual"]["caption"] = {}
    elif failure == "partial_companion":
        figure["bilingual"]["caption"] = {"zh_text": "神经元恢复。"}
    else:
        figure["record"]["caption"] = "Different original."
    save(folder, data)
    assert not inspect_gallery(folder, browser_report=browser_report(folder))["ready"]


@pytest.mark.parametrize(
    "failure",
    ["original_tampered", "preview_missing", "escaping_path", "browser_stale"],
)
def test_missing_or_changed_deliverables_never_ready(gallery, failure):
    folder, data = gallery
    report = browser_report(folder)
    asset = data["articles"][0]["figures"][0]["assets"][0]
    if failure == "original_tampered":
        Image.new("RGB", (20, 10), "blue").save(folder / "assets/figure.png")
    elif failure == "preview_missing":
        asset["preview"] = "assets/missing.png"
        save(folder, data)
    elif failure == "escaping_path":
        asset["original"] = "../external.png"
        save(folder, data)
    else:
        (folder / "assets/gallery.js").write_text("changed")
    assert not inspect_gallery(folder, browser_report=report)["ready"]


def test_specific_access_gap_is_reported_without_claiming_all_papers_downloaded(
    gallery,
):
    folder, data = gallery
    missing = deepcopy(data["articles"][0])
    missing.update(figures=[], collection_reason="Official source HTTP 401.")
    missing["bilingual"]["collection_reason"] = translated(
        "Official source HTTP 401.", "官方来源 HTTP 401。"
    )
    data["articles"].append(missing)
    save(folder, data)
    result = inspect_gallery(folder, browser_report=browser_report(folder))
    assert result["ready"] and result["status"] == "ready_with_access_gaps"
    assert len(result["access_gaps"]) == 1 and result["papers_with_figures"] == 1


def test_supplementary_requires_explicit_scope(gallery):
    folder, data = gallery
    data["articles"][0]["figures"][0]["record"]["category"] = "supplementary"
    save(folder, data)
    report = browser_report(folder)
    assert not inspect_gallery(folder, browser_report=report)["ready"]
    assert inspect_gallery(folder, browser_report=report, include_supplementary=True)[
        "ready"
    ]


def test_pending_export_deduplicates_exact_source_without_replacing_it(gallery):
    _, data = gallery
    source = BilingualText.original("Neurons recover.").to_dict()
    data["one"], data["two"] = source, deepcopy(source)
    batch = pending_batch(data)
    assert len(batch["translations"]) == 1
    assert batch["translations"][0]["original_text"] == "Neurons recover."
    assert (
        batch["translations"][0]["source_sha256"]
        == sha256(b"Neurons recover.").hexdigest()
    )
    assert source["en_text"] == source["original_text"]


def test_browser_failure_keeps_images_and_overwrites_stale_pass(gallery):
    folder, _ = gallery
    before = digest(folder / "assets/figure.png")

    def broken(_):
        raise RuntimeError("browser unavailable")

    result = finalize_gallery(folder, browser_check=broken)
    assert not result["ready"]
    assert digest(folder / "assets/figure.png") == before
    assert (
        json.loads((folder / "offline_browser_report.json").read_text())["passed"]
        is False
    )


def test_missing_gallery_title_companion_is_not_a_complete_delivery(gallery):
    folder, data = gallery
    data["bilingual"]["title"] = {}
    save(folder, data)
    assert not inspect_gallery(folder, browser_report=browser_report(folder))["ready"]
    with pytest.raises(ValueError, match="invalid_companion"):
        pending_batch(data)


def test_new_json_does_not_hide_old_pending_html(gallery):
    folder, data = gallery
    old = deepcopy(data)
    old["articles"][0]["bilingual"]["abstract"] = BilingualText.original(
        "Mitochondria recover."
    ).to_dict()
    (folder / "index.html").write_text(
        '<html><script id="gallery-data">' + json.dumps(old) + "</script></html>"
    )
    result = inspect_gallery(folder, browser_report=browser_report(folder))
    assert not result["ready"] and "html_embedded_data_mismatch" in result["problems"]


def test_early_translation_failure_invalidates_old_ready_report(gallery):
    folder, data = gallery
    (folder / "delivery_report.json").write_text('{"ready":true}')
    (folder / "offline_browser_report.json").write_text('{"passed":true}')
    data["bilingual"]["title"]["source_sha256"] = "bad"
    save(folder, data)
    result = finalize_gallery(folder)
    assert not result["ready"]
    assert not json.loads((folder / "delivery_report.json").read_text())["ready"]
    assert not json.loads((folder / "offline_browser_report.json").read_text())[
        "passed"
    ]


def test_package_includes_real_image_and_manifest(gallery, tmp_path):
    from gallery_package import package_gallery
    from zipfile import ZipFile

    folder, _ = gallery
    report = json.loads(browser_report(folder).read_text())
    (folder / "offline_browser_report.json").write_text(json.dumps(report))
    result = package_gallery(folder, tmp_path / "delivery.zip")
    with ZipFile(result["path"]) as bundle:
        assert "gallery/index.html" in bundle.namelist()
        report = json.loads(bundle.read("gallery/delivery_report.json"))
        assert report["ready"] and report["verified_viewable_assets"] == 1
        assert "gallery/assets/figure.png" in bundle.namelist()
        manifest = json.loads(bundle.read("SHA256_MANIFEST.json"))
        assert (
            sha256(bundle.read("gallery/assets/figure.png")).hexdigest()
            == manifest["assets/figure.png"]
        )


def test_package_rechecks_tampered_media_and_retains_existing_zip(gallery, tmp_path):
    from gallery_package import package_gallery

    folder, _ = gallery
    report = json.loads(browser_report(folder).read_text())
    (folder / "offline_browser_report.json").write_text(json.dumps(report))
    output = tmp_path / "delivery.zip"
    output.write_bytes(b"existing delivery")
    Image.new("RGB", (19, 19), "blue").save(folder / "assets/figure.png")
    with pytest.raises(ValueError, match="not ready"):
        package_gallery(folder, output)
    assert output.read_bytes() == b"existing delivery"


def test_empty_completed_translation_stays_a_preview(gallery):
    from gallery_generator import render

    _, data = gallery
    data["bilingual"]["title"]["zh_text"] = ""
    page = render(data)
    assert "translation incomplete" in page
    assert "Chinese and English text complete" not in page


@pytest.mark.parametrize("changed", ["assets/figure.png", "assets/gallery.js"])
def test_package_bound_to_validation_hashes_before_manifest(
    gallery, tmp_path, monkeypatch, changed
):
    import gallery_package

    folder, _ = gallery
    report = json.loads(browser_report(folder).read_text())
    (folder / "offline_browser_report.json").write_text(json.dumps(report))
    original_inspect = gallery_package.inspect_gallery

    def change_after_check(*args, **kwargs):
        result = original_inspect(*args, **kwargs)
        (folder / changed).write_bytes(b"changed after validation")
        return result

    monkeypatch.setattr(gallery_package, "inspect_gallery", change_after_check)
    output = tmp_path / "delivery.zip"
    output.write_bytes(b"previous delivery")
    with pytest.raises(ValueError, match="changed before packaging"):
        gallery_package.package_gallery(folder, output)
    assert output.read_bytes() == b"previous delivery"
