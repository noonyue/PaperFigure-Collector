"""Access-boundary regressions found during independent review."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from lxml import etree

from test_html_figures import (
    DOI,
    URL,
    MEDIA,
    PREVIEW,
    page,
    figure,
    FixtureTransport,
    Response,
    Session,
)
from html_springer import parse_article, parse_detail
from html_transport import HtmlTransport, HtmlAccessError, robots_allowed
from html_figure_acquisition import collect_html
from html_figure_workflow import acquire


def test_detail_resources_cannot_leak_from_other_same_doi_figure():
    a = parse_article(page(figure()), URL)
    second = figure(
        image=MEDIA.replace("test.png", "other.png"), label="Fig. 2: Other experiment."
    ).replace('id="Fig1"', 'id="Fig2"')
    resources, _ = parse_detail(
        page(figure(image=MEDIA) + second), URL + "/figures/1", a, a.figures[0]
    )
    assert [r.url for r in resources] == [MEDIA]


def test_empty_html_is_a_recorded_failure_not_crash(tmp_path):
    path, counts = collect_html(DOI, tmp_path, transport=FixtureTransport(b""))
    assert counts["discovered_figures"] is None
    assert (
        json.loads(path.read_text(encoding="utf8"))["html_discovery"]["failure_code"]
        == "invalid_html_document"
    )


@pytest.mark.parametrize(
    "suffix", [".pdf", ".PDF", ".%70%64%66", "?format=pdf", "?as=pdf"]
)
def test_pdf_redirect_never_requested(tmp_path, suffix):
    target = URL + suffix
    mapping = {
        "https://www.nature.com/robots.txt": Response(
            b"User-agent: *", mime="text/plain"
        ),
        URL: Response(status=302, headers={"Location": target}),
    }
    session = Session(mapping)
    client = HtmlTransport(tmp_path, session=session)
    with pytest.raises(HtmlAccessError, match="pdf"):
        client.get(URL, "article")
    assert target not in session.calls


@pytest.mark.parametrize("path", ["/articles/x/figures/1", "/articles/x/%66igures/1"])
def test_robots_unreserved_percent_encoding_obeys_same_rule(path):
    assert not robots_allowed(
        "User-agent: *\nDisallow: /articles/*/figures/", "https://www.nature.com" + path
    )


def test_generic_third_party_credit_is_not_auto_allowed(tmp_path):
    raw = page(
        figure(
            caption="<p>Image © Example Laboratory, all rights reserved.</p>",
            image=MEDIA,
        ),
        licensed=True,
    )
    client = FixtureTransport(raw)
    path, c = collect_html(DOI, tmp_path, transport=client)
    data = json.loads(path.read_text(encoding="utf8"))
    assert c["saved_assets"] == 0
    assert data["rights"][0]["permissions"]["C"] == "unknown"
    assert not client.image_calls


def test_no_caption_does_not_imply_no_credit_exception(tmp_path):
    client = FixtureTransport(page(figure(caption=None), licensed=True))
    path, c = collect_html(DOI, tmp_path, transport=client)
    assert c["saved_assets"] == 0
    assert (
        json.loads(path.read_text(encoding="utf8"))["assets"][0]["provenance"][
            "reason_code"
        ]
        == "caption_not_available_rights_unreviewed"
    )


@pytest.mark.parametrize(
    "error", [etree.XMLSyntaxError("bad", 1, 1, 1), TypeError("bad source")]
)
def test_broken_legacy_source_does_not_prevent_html(tmp_path, error):
    calls = []

    def old(*args):
        raise error

    def html(identifier, out):
        calls.append("html")
        out.mkdir(parents=True)
        p = out / "web.json"
        p.write_text("{}")
        return p, {}

    sources, attempts = acquire(
        DOI, tmp_path, existing_collector=old, html_collector=html
    )
    assert calls == ["html"] and attempts[0]["status"] == "failed"


def test_verified_public_snapshot_avoids_article_refetch(tmp_path):
    raw = page(figure(), licensed=True)
    snap = tmp_path / "saved.html"
    snap.write_bytes(raw)
    receipt = tmp_path / "receipt.json"
    receipt.write_text(
        json.dumps(
            {
                "status": 200,
                "final_url": URL,
                "sha256": sha256(raw).hexdigest(),
                "observed_at": "2026-11-21T10:40:00+00:00",
            }
        )
    )

    class Client(FixtureTransport):
        def get(self, url, kind):
            assert kind != "article"
            return super().get(url, kind)

    path, c = collect_html(
        DOI,
        tmp_path / "out",
        transport=Client(raw),
        article_snapshot=snap,
        snapshot_receipt=receipt,
    )
    data = json.loads(path.read_text(encoding="utf8"))
    assert c["saved_preview_figures"] == 1
    assert data["revision"]["version_verified"] is False
    assert data["metadata"]["html_source_mode"] == "verified_saved_public_html"


def test_mismatched_snapshot_is_not_used(tmp_path):
    snap = tmp_path / "saved.html"
    snap.write_bytes(page(figure(), licensed=True))
    receipt = tmp_path / "receipt.json"
    receipt.write_text(
        json.dumps({"status": 200, "final_url": URL, "sha256": "0" * 64})
    )
    path, c = collect_html(
        DOI,
        tmp_path / "out",
        transport=FixtureTransport(b""),
        article_snapshot=snap,
        snapshot_receipt=receipt,
    )
    assert c["discovered_figures"] is None
    assert (
        json.loads(path.read_text())["html_discovery"]["failure_code"]
        == "snapshot_receipt_mismatch"
    )


def test_workflow_requires_snapshot_receipt_pair(tmp_path):
    with pytest.raises(ValueError, match="together"):
        acquire(DOI, tmp_path, article_snapshot=tmp_path / "x.html")


def test_article_in_press_is_not_marked_verified_published(tmp_path):
    raw = page(figure(), licensed=True).replace(
        b"</head>", b'<script>{"articleInPress":"true"}</script></head>'
    )
    path, _ = collect_html(DOI, tmp_path, transport=FixtureTransport(raw))
    revision = json.loads(path.read_text(encoding="utf8"))["revision"]
    assert revision["version_kind"] == "unknown" and not revision["version_verified"]


def test_invalid_image_keeps_resource_url_and_failure(tmp_path):
    class Invalid(FixtureTransport):
        def get(self, url, kind):
            from html_transport import Fetched

            if kind == "image":
                return Fetched(
                    b"not an image",
                    url,
                    "image/png",
                    sha256(b"not an image").hexdigest(),
                )
            return super().get(url, kind)

    path, c = collect_html(
        DOI, tmp_path, transport=Invalid(page(figure(image=MEDIA), licensed=True))
    )
    data = json.loads(path.read_text(encoding="utf8"))
    assert c["saved_assets"] == 0 and data["assets"][0]["source_url"] == MEDIA
    assert data["assets"][0]["file_path"] is None


def test_multiple_physical_images_stay_linked_to_one_figure(tmp_path):
    second = MEDIA.replace("test.png", "panel-two.png")
    raw = page(
        figure(image=MEDIA, extra=f'<a href="{second}">second object</a>'),
        licensed=True,
    )
    path, c = collect_html(DOI, tmp_path, transport=FixtureTransport(raw))
    d = json.loads(path.read_text(encoding="utf8"))
    assert len(d["figures"]) == 1 and len(d["assets"]) == 2
    assert {a["figure_id"] for a in d["assets"]} == {d["figures"][0]["figure_id"]}


def test_saved_gallery_preserves_links_types_and_original_caption(tmp_path):
    from gallery_generator import generate

    path, _ = collect_html(
        DOI,
        tmp_path / "archive",
        transport=FixtureTransport(page(figure(), licensed=True)),
    )
    gallery = generate([(path, path.parent)], tmp_path / "gallery", "HTML figure test")
    f = gallery["articles"][0]["figures"][0]
    assert f["record"]["caption"] == "a, Live cells at 5 μm.\nb, n = 3; P < 0.05."
    assert f["assets"][0]["record"]["acquisition_method"] == "publisher_html_preview"
    assert f["assets"][0]["record"]["provenance"]["page_url"] == URL + "/figures/1"
    assert f["assets"][0]["rights"]["permissions"]["F"] == "unknown"


def test_real_springer_satellite_structure_scopes_one_primary_figure():
    a = parse_article(page(figure()), URL)
    raw = page(
        '<article><header><h1 id="Fig1">Fig. 1</h1></header>'
        + figure(image=MEDIA)
        + "</article><aside>"
        + figure(image=MEDIA.replace("test.png", "related.png"), label="Fig. 2")
        + "</aside>"
    )
    resources, caption = parse_detail(raw, URL + "/figures/1", a, a.figures[0])
    assert [r.url for r in resources] == [MEDIA]


def test_graphical_abstract_section_without_figure_tag_is_identified():
    a = parse_article(
        page(
            '<section data-title="Graphical Abstract"><div><h2>Graphical Abstract</h2><img src="'
            + MEDIA
            + '"></div></section>'
        ),
        URL,
    )
    assert len(a.figures) == 1 and a.figures[0].category == "graphical_abstract"


def test_local_snapshot_needs_observation_time(tmp_path):
    raw = page(figure(), licensed=True)
    snap = tmp_path / "page.html"
    snap.write_bytes(raw)
    receipt = tmp_path / "receipt.json"
    receipt.write_text(
        json.dumps({"status": 200, "final_url": URL, "sha256": sha256(raw).hexdigest()})
    )
    _, counts = collect_html(
        DOI,
        tmp_path / "out",
        transport=FixtureTransport(raw),
        article_snapshot=snap,
        snapshot_receipt=receipt,
    )
    assert counts["discovered_figures"] is None


def test_failed_full_resource_falls_back_only_to_explicit_preview(tmp_path):
    from html_transport import HtmlAccessError

    class Client(FixtureTransport):
        def get(self, url, kind):
            if kind == "image" and url == MEDIA:
                raise HtmlAccessError("http_404", url)
            return super().get(url, kind)

    raw = page(
        figure(image=PREVIEW, extra='<a href="' + MEDIA + '">Full size</a>'),
        licensed=True,
    )
    path, c = collect_html(DOI, tmp_path, transport=Client(raw))
    d = json.loads(path.read_text(encoding="utf8"))
    assert c["saved_preview_figures"] == 1 and c["saved_full_size_figures"] == 0
    assert {a["source_url"] for a in d["assets"]} == {MEDIA, PREVIEW}
    assert (
        next(a for a in d["assets"] if a["source_url"] == PREVIEW)["status"]
        == "downloaded"
    )


def test_failed_write_cannot_claim_local_file_or_downloaded(tmp_path, monkeypatch):
    write = Path.write_bytes

    def fail_image(path, data):
        if path.suffix == ".png":
            raise OSError("disk error")
        return write(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail_image)
    path, c = collect_html(
        DOI,
        tmp_path,
        transport=FixtureTransport(page(figure(image=MEDIA), licensed=True)),
    )
    a = json.loads(path.read_text(encoding="utf8"))["assets"][0]
    assert c["saved_assets"] == 0 and a["status"] == "detected_not_accessible"
    assert a["file_path"] is None and a["sha256"] is None
    assert a["source_url"] == MEDIA and a["provenance"]["reason_code"] == "OSError"


@pytest.mark.parametrize("suffix", [".pdf", ".%70%64%66", "?format=pdf", "?as=pdf"])
def test_existing_source_session_boundary_blocks_pdf_before_send(
    tmp_path, monkeypatch, suffix
):
    import research_pipeline as pipeline
    from html_figure_workflow import collect_existing
    from types import SimpleNamespace

    class FakeSession:
        def __init__(self):
            self.sent = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send(self, prepared, **kwargs):
            self.sent.append(prepared.url)
            raise AssertionError("PDF reached underlying send")

    session = FakeSession()
    monkeypatch.setattr(pipeline.core, "session", lambda: session)

    def old(client, paper, folder, request):
        client.send(SimpleNamespace(url=URL + suffix))

    monkeypatch.setattr(pipeline, "collect_open_archive", old)
    with pytest.raises(PermissionError, match="PDF"):
        collect_existing(DOI, tmp_path)
    assert not session.sent
