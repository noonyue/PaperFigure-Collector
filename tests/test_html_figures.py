"""HTML discovery, access controls and edition/rendition regression tests."""

from io import BytesIO
from pathlib import Path
import json

import pytest
from PIL import Image

from html_springer import (
    normalize_input,
    official_url,
    parse_article,
    parse_detail,
    HtmlResource,
)
from html_transport import HtmlTransport, HtmlAccessError, Fetched, robots_allowed
from html_figure_acquisition import collect_html
from html_figure_workflow import acquire

DOI = "10.1038/s41467-024-12345-6"
URL = "https://www.nature.com/articles/s41467-024-12345-6"
MEDIA = "https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs41467-024-12345-6/MediaObjects/test.png"
PREVIEW = MEDIA.replace("/full/", "/lw685/")
OTHER = "https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs41467-024-99999-9/MediaObjects/test.png"


def page(content="", licensed=False, doi=DOI):
    license_html = (
        (
            '<section data-title="Rights and permissions"><p>This article is licensed '
            '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY</a></p></section>'
        )
        if licensed
        else ""
    )
    return (
        '<html><head><meta name="citation_doi" content="' + doi + '">'
        '<meta name="citation_title" content="Example original research">'
        '<meta name="citation_publication_date" content="2024-05-01"></head><body>'
        '<img src="https://media.springernature.com/full/logo.svg" alt="Logo">'
        + content
        + license_html
        + "</body></html>"
    ).encode()


def figure(
    caption="<p>a, Live cells at 5 μm.</p><p>b, n = 3; P &lt; 0.05.</p>",
    image=PREVIEW,
    label="Fig. 1: Complete title.",
    extra="",
):
    desc = (
        f'<div data-test="bottom-caption" id="figure-1-desc">{caption}</div>'
        if caption is not None
        else ""
    )
    return (
        '<figure><figcaption><b id="Fig1">' + label + "</b></figcaption>"
        f'<img src="{image}" width="6" height="4" aria-describedby="figure-1-desc">'
        '<a href="/articles/s41467-024-12345-6/figures/1">Full size image</a>'
        + desc
        + extra
        + "</figure>"
    )


@pytest.mark.parametrize("value", [DOI, URL, "https://doi.org/" + DOI])
def test_input_equivalence(value):
    assert normalize_input(value)[0] == DOI


@pytest.mark.parametrize(
    "value",
    [
        "http://www.nature.com/articles/x",
        "file:///D:/secret",
        "https://evil.com/articles/x",
        "https://www.nature.com:8443/articles/x",
        "https://u:p@www.nature.com/articles/x",
        "https://www.nature.com/articles/x?redirect=evil",
        "https://www.nature.com/articles/x#y",
        "https://www.nature.com/./articles/x",
        "https://www.nature.com/%2e%2e/articles/x",
    ],
)
def test_unsafe_inputs_rejected(value):
    with pytest.raises(ValueError):
        normalize_input(value)


def test_springer_input_supported():
    doi, url = normalize_input("10.1007/s00018-022-04150-3")
    assert doi == "10.1007/s00018-022-04150-3"
    assert url.startswith("https://link.springer.com/article/")


def test_primary_doi_must_match():
    with pytest.raises(ValueError, match="doi"):
        parse_article(page(figure(), doi="10.1038/wrong"), URL)


def test_unicode_and_complete_paragraphs_preserved():
    article = parse_article(page(figure()), URL)
    assert len(article.figures) == 1
    f = article.figures[0]
    assert f.caption == "a, Live cells at 5 μm.\nb, n = 3; P < 0.05."
    assert f.heading == "Fig. 1: Complete title."
    assert f.category == "main"
    assert f.caption_status == "full_on_article_page"


def test_subscription_title_is_not_a_full_caption():
    f = parse_article(page(figure(caption=None)), URL).figures[0]
    assert f.caption is None and f.caption_status == "title_only"
    assert f.heading.endswith("Complete title.")


def test_extended_data_not_supplementary_and_ordinal_from_label():
    item = (
        '<div data-test="supp-item" id="Fig7"><h3><a '
        'href="/articles/s41467-024-12345-6/figures/7" '
        f'data-supp-info-image="{PREVIEW}">Extended Data Fig. 1 Full title.</a></h3>'
        '<div class="c-article-supplementary__description"><p>Full ED caption.</p></div></div>'
    )
    a = parse_article(
        page(item + '<div data-test="supp-item"><h3>Supplementary Fig. 2</h3></div>'),
        URL,
    )
    assert len(a.figures) == 1
    f = a.figures[0]
    assert (f.category, f.ordinal, f.locator) == ("extended_data", 1, "Fig7")
    assert f.caption == "Full ED caption."
    assert f.resources[0].role == "publisher_web_preview"


def test_graphical_abstract_requires_explicit_role():
    ga = (
        '<figure class="graphical-abstract"><figcaption>Graphical Abstract</figcaption>'
        + f'<img src="{MEDIA}"></figure>'
    )
    a = parse_article(page(figure() + ga), URL)
    assert [f.category for f in a.figures] == ["graphical_abstract", "main"]


def test_social_and_logo_not_promoted_to_graphical_abstract():
    raw = page(figure()).replace(
        b"</head>",
        ('<meta property="og:image" content="' + MEDIA + '"></head>').encode(),
    )
    a = parse_article(raw, URL)
    assert len(a.figures) == 1 and a.figures[0].category == "main"
    assert a.candidates[0]["status"] == "candidate_needs_review"
    assert not any("logo" in r.url for f in a.figures for r in f.resources)


def test_preview_url_never_rewritten_to_full():
    f = parse_article(page(figure()), URL).figures[0]
    assert [(r.url, r.role) for r in f.resources] == [
        (PREVIEW, "publisher_web_preview")
    ]


def test_full_url_must_be_explicit_and_bound_to_doi():
    f = parse_article(
        page(figure(extra=f'<a href="{MEDIA}">Download image</a><img src="{OTHER}">')),
        URL,
    ).figures[0]
    assert any(r.url == MEDIA and r.role == "publisher_full_size" for r in f.resources)
    assert not any(r.url == OTHER for r in f.resources)


def test_duplicate_label_cannot_silently_mismatch_captions():
    with pytest.raises(ValueError, match="duplicate"):
        parse_article(page(figure() + figure(caption="<p>Wrong caption</p>")), URL)


def test_caption_license_is_not_article_license():
    f = figure(
        caption='<p>Adapted from <a href="https://creativecommons.org/licenses/by/4.0/">CC BY</a>.</p>'
    )
    assert parse_article(page(f), URL).license_url is None
    assert parse_article(page(f, licensed=True), URL).license_url.endswith("/by/4.0/")


def test_web_and_print_renditions_not_merged():
    f = parse_article(
        page(
            figure(
                image=MEDIA,
                extra=f'<a data-edition="print-only" href="{MEDIA}">Print rendition</a>',
            )
        ),
        URL,
    ).figures[0]
    assert {r.edition for r in f.resources} == {"web_only", "print_only"}


def test_detail_caption_conflict_rejected():
    article = parse_article(page(figure()), URL)
    with pytest.raises(ValueError, match="caption_conflict"):
        parse_detail(
            page(figure(caption="<p>Different experiment.</p>", image=MEDIA)),
            URL + "/figures/1",
            article,
            article.figures[0],
        )


def test_detail_full_resource_exact():
    a = parse_article(page(figure()), URL)
    r, c = parse_detail(page(figure(image=MEDIA)), URL + "/figures/1", a, a.figures[0])
    assert r[0].url == MEDIA and c == a.figures[0].caption


@pytest.mark.parametrize(
    "url,expected",
    [
        (URL, True),
        (URL + "/figures/1", False),
        (URL + "/figures", False),
        (URL + "/tables/1", True),
    ],
)
def test_robots_wildcards(url, expected):
    assert robots_allowed("User-agent: *\nDisallow: /*/figures\n", url) == expected


def test_robots_longest_rule_allow_tie_and_specific_agent():
    rules = "User-agent: *\nDisallow: /\nUser-agent: PaperFigure-Collector\nDisallow: /articles/\nAllow: /articles/ok$\n"
    assert robots_allowed(rules, "https://www.nature.com/articles/ok")
    assert not robots_allowed(rules, URL)
    assert not robots_allowed(rules, "https://www.nature.com/articles/ok/more")
    assert robots_allowed(
        "User-agent: *\nDisallow: /a\nAllow: /a", "https://www.nature.com/a"
    )


class Response:
    def __init__(self, data=b"", status=200, mime="text/html", headers=None):
        self.data, self.status_code = data, status
        self.headers = {"Content-Type": mime, **(headers or {})}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, chunk_size):
        yield self.data


class Session:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        return self.mapping[url]


def transport(tmp_path, content, **kwargs):
    mapping = {
        "https://www.nature.com/robots.txt": Response(
            b"User-agent: *\n", mime="text/plain"
        ),
        URL: content,
    }
    return HtmlTransport(tmp_path, session=Session(mapping), **kwargs)


def test_login_redirect_stops_without_requesting_login(tmp_path):
    t = transport(
        tmp_path,
        Response(status=302, headers={"Location": "https://idp.nature.com/authorize"}),
    )
    with pytest.raises(HtmlAccessError, match="redirect"):
        t.get(URL, "article")
    assert t.session.calls == ["https://www.nature.com/robots.txt", URL]


@pytest.mark.parametrize("code", [401, 403, 429])
def test_access_status_stops_host_and_records_reason(tmp_path, code):
    t = transport(tmp_path, Response(status=code))
    with pytest.raises(HtmlAccessError, match=str(code)):
        t.get(URL, "article")
    first = len(t.session.calls)
    with pytest.raises(HtmlAccessError):
        t.get(URL, "article")
    assert len(t.session.calls) == first
    assert any(e.get("error") == "http_" + str(code) for e in t.events)


def test_challenge_200_is_not_html_article(tmp_path):
    t = transport(tmp_path, Response(b"<title>Checking your browser</title>"))
    with pytest.raises(HtmlAccessError, match="challenge_page"):
        t.get(URL, "article")


def test_robots_html_challenge_fails_closed(tmp_path):
    s = Session(
        {
            "https://www.nature.com/robots.txt": Response(
                b"<html>Not a robots file</html>"
            )
        }
    )
    t = HtmlTransport(tmp_path, session=s)
    with pytest.raises(HtmlAccessError, match="robots_unavailable"):
        t.get(URL, "article")
    assert s.calls == ["https://www.nature.com/robots.txt"]


def test_robots_blocks_figure_without_fetch(tmp_path):
    s = Session(
        {
            "https://www.nature.com/robots.txt": Response(
                b"User-agent: *\nDisallow: /*/figures", mime="text/plain"
            )
        }
    )
    t = HtmlTransport(tmp_path, session=s)
    with pytest.raises(HtmlAccessError, match="robots_disallowed"):
        t.get(URL + "/figures/1", "figure_page")
    assert len(s.calls) == 1


def test_pdf_url_rejected_before_content_request(tmp_path):
    t = transport(tmp_path, Response())
    with pytest.raises(HtmlAccessError, match="pdf"):
        t.get(URL + ".pdf", "article")
    assert URL + ".pdf" not in t.session.calls


def test_malicious_redirect_host_never_requested(tmp_path):
    t = transport(
        tmp_path, Response(status=302, headers={"Location": "https://127.0.0.1/secret"})
    )
    with pytest.raises(HtmlAccessError):
        t.get(URL, "article")
    assert len(t.session.calls) == 2


def png():
    out = BytesIO()
    Image.new("RGB", (6, 4), "blue").save(out, format="PNG")
    return out.getvalue()


class FixtureTransport:
    def __init__(self, raw):
        self.raw = raw
        self.events = []
        self.image_calls = []

    def get(self, url, kind):
        if kind == "figure_page":
            raise HtmlAccessError("robots_disallowed", url)
        raw = png() if kind == "image" else self.raw
        if kind == "image":
            self.image_calls.append(url)
        from hashlib import sha256

        return Fetched(
            raw,
            url,
            "image/png" if kind == "image" else "text/html",
            sha256(raw).hexdigest(),
        )


def test_unlicensed_subscription_is_link_only(tmp_path):
    t = FixtureTransport(page(figure(image=MEDIA)))
    path, c = collect_html(DOI, tmp_path, transport=t)
    d = json.loads(path.read_text(encoding="utf8"))
    assert c["discovered_figures"] == 1 and c["saved_assets"] == 0
    assert not t.image_calls
    assert d["assets"][0]["source_url"] == MEDIA
    assert d["assets"][0]["provenance"]["reason_code"] == "license_unknown_link_only"
    assert set(d["rights"][0]["permissions"].values()) == {"unknown"}


def test_open_preview_saved_as_preview_with_actual_dimensions(tmp_path):
    t = FixtureTransport(page(figure(), licensed=True))
    path, c = collect_html(DOI, tmp_path, transport=t)
    d = json.loads(path.read_text(encoding="utf8"))
    a = d["assets"][0]
    assert c["saved_preview_figures"] == 1 and c["saved_full_size_figures"] == 0
    assert (
        a["quality_claim"] == "publisher_web_preview"
        and a["acquisition_method"] == "publisher_html_preview"
    )
    assert (a["width"], a["height"]) == (6, 4)
    assert (tmp_path / a["file_path"]).read_bytes() == png()
    assert d["rights"][0]["permissions"]["F"] == "unknown"


def test_open_explicit_full_saved_with_original_bytes_and_sha(tmp_path):
    t = FixtureTransport(page(figure(image=MEDIA), licensed=True))
    path, c = collect_html(DOI, tmp_path, transport=t)
    d = json.loads(path.read_text(encoding="utf8"))
    a = d["assets"][0]
    from hashlib import sha256

    assert c["saved_full_size_figures"] == 1
    assert a["sha256"] == sha256(png()).hexdigest()
    assert a["source_version_id"] == d["revision"]["revision_id"]
    assert a["acquisition_method"] == "publisher_html_full"


def test_third_party_not_automatically_archived(tmp_path):
    t = FixtureTransport(
        page(
            figure(caption="<p>Adapted with permission. Copyright Elsevier.</p>"),
            licensed=True,
        )
    )
    path, c = collect_html(DOI, tmp_path, transport=t)
    d = json.loads(path.read_text(encoding="utf8"))
    assert c["saved_assets"] == 0 and not t.image_calls
    assert d["rights"][0]["third_party"] is None
    assert d["rights"][0]["permissions"]["C"] == "unknown"


def test_acquisition_output_does_not_overwrite_existing_inventory(tmp_path):
    t = FixtureTransport(page(figure()))
    collect_html(DOI, tmp_path, transport=t)
    with pytest.raises(ValueError, match="new_html_collection"):
        collect_html(DOI, tmp_path, transport=t)


def test_failure_never_claims_no_figures_exist(tmp_path):
    class Blocked(FixtureTransport):
        def get(self, url, kind):
            raise HtmlAccessError("http_403", url)

    path, c = collect_html(DOI, tmp_path, transport=Blocked(b""))
    assert c["discovered_figures"] is None and c["discovery_status"] == "not_accessible"


def test_existing_pdf_failure_does_not_prevent_html(tmp_path):
    calls = []

    def old(identifier, out):
        calls.append("old")
        raise PermissionError("PDF unavailable")

    def web(identifier, out):
        calls.append("html")
        out.mkdir(parents=True)
        p = out / "html.inventory.json"
        p.write_text("{}")
        return p, {"saved_assets": 1}

    sources, attempts = acquire(
        DOI, tmp_path, existing_collector=old, html_collector=web
    )
    assert calls == ["old", "html"] and sources[0]["source"] == "html"
    assert attempts[0]["status"] == "failed"


def test_html_only_never_invokes_existing_or_pdf(tmp_path):
    def old(*args):
        raise AssertionError("Existing/PDF must not run")

    def web(identifier, out):
        out.mkdir(parents=True)
        p = out / "x.json"
        p.write_text("{}")
        return p, {}

    sources, _ = acquire(
        URL,
        tmp_path,
        source_order=("html",),
        existing_collector=old,
        html_collector=web,
    )
    assert len(sources) == 1


def test_source_versions_kept_separate(tmp_path):
    def source(identifier, out):
        out.mkdir(parents=True)
        p = out / "inventory.json"
        p.write_text("{}")
        return p, {}

    sources, _ = acquire(
        URL, tmp_path, existing_collector=source, html_collector=source
    )
    assert {s["source"] for s in sources} == {"html", "existing"}
    assert sources[0]["path"] != sources[1]["path"]
