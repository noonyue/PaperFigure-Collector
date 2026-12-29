"""Structured Nature/Springer HTML discovery; no network or CDN URL guessing."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from urllib.parse import unquote, urljoin, urlsplit

from lxml import html, etree

ARTICLE_HOSTS = {
    "www.nature.com",
    "nature.com",
    "link.springer.com",
    "link.springernature.com",
}
MEDIA_HOSTS = {"media.springernature.com", "static-content.springer.com"}
DOI_RE = re.compile(r"10\.(?:1038|1007|1186)/[a-z0-9._;()/:+-]+", re.I)
MAIN_LABEL = re.compile(r"^(?:Fig(?:ure)?\.?)\s*(\d+)\b", re.I)
ED_LABEL = re.compile(r"^Extended\s+Data\s+Fig(?:ure)?\.?\s*(\d+)\b", re.I)
GA_LABEL = re.compile(r"^Graphical[\s-]+Abstract\b", re.I)


def official_url(value: str, base: str, *, media: bool = False) -> str:
    if not value or any(ord(c) <= 32 for c in value) or "\\" in value:
        raise ValueError("unsafe_official_url")
    result = urljoin(base, value)
    p = urlsplit(result)
    hosts = MEDIA_HOSTS if media else ARTICLE_HOSTS
    if (
        p.scheme != "https"
        or p.hostname not in hosts
        or p.username
        or p.password
        or p.port not in (None, 443)
    ):
        raise ValueError("unsupported_official_host")
    if any(part in {".", ".."} for part in unquote(p.path).split("/")):
        raise ValueError("unsafe_official_path")
    return result


def normalize_input(value: str) -> tuple[str, str]:
    value = value.strip()
    if value.startswith("https://doi.org/"):
        value = unquote(urlsplit(value).path.lstrip("/"))
    if DOI_RE.fullmatch(value):
        doi = value.lower()
        if doi.startswith("10.1038/"):
            return doi, "https://www.nature.com/articles/" + doi.split("/", 1)[1]
        return doi, "https://link.springer.com/article/" + doi
    url = official_url(value, value)
    path = unquote(urlsplit(url).path).rstrip("/")
    if urlsplit(url).query or urlsplit(url).fragment:
        raise ValueError("article_input_must_not_have_query_or_fragment")
    if urlsplit(url).hostname in {"nature.com", "www.nature.com"}:
        m = re.fullmatch(r"/articles/([a-z0-9._-]+)", path, re.I)
        if m:
            return "10.1038/" + m[1].lower(), url
    else:
        m = re.fullmatch(r"/article/(10\.(?:1007|1186|1038)/.+)", path, re.I)
        if m and DOI_RE.fullmatch(m[1]):
            return m[1].lower(), url
    raise ValueError("unsupported_article_input")


def document(raw: bytes):
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("html_size_limit")
    try:
        return html.fromstring(
            raw, parser=html.HTMLParser(encoding="utf-8", no_network=True)
        )
    except (etree.ParserError, etree.XMLSyntaxError) as error:
        raise ValueError("invalid_html_document") from error


def text(node) -> str:
    return node.text_content().strip() if node is not None else ""


def paragraphs(node) -> str | None:
    if node is None:
        return None
    parts = node.xpath("./p")
    return "\n".join(text(p) for p in parts).strip() if parts else text(node) or None


def dimensions(node) -> tuple[int | None, int | None]:
    def number(value):
        return int(value) if value and re.fullmatch(r"[1-9]\d{0,5}", value) else None

    return number(node.get("width")), number(node.get("height"))


@dataclass
class HtmlResource:
    url: str
    role: str
    width: int | None = None
    height: int | None = None
    edition: str = "web_only"


@dataclass
class HtmlFigure:
    label: str
    category: str
    ordinal: int
    heading: str
    caption: str | None
    locator: str
    page_url: str
    caption_status: str
    resources: list[HtmlResource] = field(default_factory=list)
    credit_line: str | None = None


@dataclass
class HtmlArticle:
    doi: str
    url: str
    title: str
    abstract: str | None
    journal: str | None
    publication_date: str | None
    license_url: str | None
    license_text: str | None
    figures: list[HtmlFigure]
    candidates: list[dict]
    warnings: list[str] = field(default_factory=list)


def primary_doi(doc, expected: str) -> None:
    found = {
        x.strip().lower() for x in doc.xpath("//meta[@name='citation_doi']/@content")
    }
    if found != {expected.lower()}:
        raise ValueError("primary_doi_missing_or_mismatched")


def resource_links(node, base: str, doi: str) -> list[HtmlResource]:
    result = {}
    # Only scientific figure containers enter this function.
    for item in node.xpath(".//img | .//a[@href or @data-supp-info-image]"):
        values = [
            item.get("src"),
            item.get("data-src"),
            item.get("data-supp-info-image"),
        ]
        if item.tag == "a":
            values.append(item.get("href"))
        width, height = dimensions(item)
        for value in filter(None, values):
            try:
                url = official_url(value, base, media=True)
            except ValueError:
                continue
            decoded = unquote(urlsplit(url).path).lower()
            if doi.lower() not in decoded or not re.search(
                r"\.(?:png|jpe?g|tiff?|webp|gif)$", decoded
            ):
                continue
            full = "/full/" in decoded
            edition = item.get("data-edition", "").replace("-", "_")
            if edition not in {"print_only", "web_only"}:
                edition = "web_only"
            result[(url, edition)] = HtmlResource(
                url,
                "publisher_full_size" if full else "publisher_web_preview",
                width,
                height,
                edition,
            )
    return list(result.values())


def label_parts(heading: str, node) -> tuple[str, str, int] | None:
    if m := ED_LABEL.match(heading):
        return "extended_data", "Extended Data Fig. " + m[1], int(m[1])
    marks = " ".join(
        [
            node.get("class", ""),
            node.get("data-fig-type", ""),
            node.get("fig-type", ""),
            node.get("data-abstract-type", ""),
        ]
    ).lower()
    if GA_LABEL.match(heading) or re.search(r"\bgraphical(?:-abstract)?\b", marks):
        return "graphical_abstract", "Graphical Abstract", 0
    if m := MAIN_LABEL.match(heading):
        return "main", "Fig. " + m[1], int(m[1])
    return None


def parse_article(raw: bytes, url: str, expected_doi: str | None = None) -> HtmlArticle:
    doi, canonical = normalize_input(url)
    if expected_doi and doi != expected_doi.lower():
        raise ValueError("input_doi_mismatch")
    doc = document(raw)
    primary_doi(doc, doi)
    meta = lambda name: next(iter(doc.xpath("//meta[@name=$n]/@content", n=name)), None)
    title = meta("citation_title") or text(next(iter(doc.xpath("//h1")), None))
    if not title:
        raise ValueError("article_title_missing")
    abstracts = doc.xpath("//*[@data-title='Abstract'] | //*[@id='Abs1']")
    abstract = None
    if abstracts:
        ps = abstracts[0].xpath(".//p[not(ancestor::figure)]")
        abstract = "\n".join(text(p) for p in ps) or None
    license_url = license_text = None
    for section in doc.xpath("//section | //div[@id='rightslink-content']"):
        headings = " ".join(section.xpath("./h2//text() | ./h3//text()")).lower()
        if (
            "rights and permissions" not in headings
            and section.get("id") != "rightslink-content"
            and section.get("data-title") != "Rights and permissions"
        ):
            continue
        for anchor in section.xpath(
            ".//a[contains(@href,'creativecommons.org/licenses/')]"
        ):
            p = urlsplit(anchor.get("href"))
            if p.hostname == "creativecommons.org" and re.fullmatch(
                r"/licenses/(?:by|by-nc|by-nd|by-nc-nd|by-sa|by-nc-sa)/4\.0/?", p.path
            ):
                license_url = "https://creativecommons.org" + p.path
                license_text = text(anchor.getparent())
                break
        if license_url:
            break
    figures = []
    containers = doc.xpath("//figure | //*[@data-test='supp-item']")
    for section in doc.xpath(
        "//section[@data-title='Graphical Abstract'] | //*[@data-abstract-type='graphical']"
    ):
        if not section.xpath(".//figure") and section not in containers:
            containers.append(section)
    identities = set()
    for node in containers:
        heads = node.xpath("./figcaption | ./h3 | ./h4")
        if not heads and node.get("data-title") == "Graphical Abstract":
            heads = node.xpath(".//h2")
        heading = (
            text(heads[0])
            if heads
            else (
                "Graphical Abstract"
                if node.get("data-abstract-type") == "graphical"
                else ""
            )
        )
        parts = label_parts(heading, node)
        if not parts:
            continue
        category, label, ordinal = parts
        identity = (category, ordinal)
        if identity in identities:
            raise ValueError("ambiguous_duplicate_figure_label")
        identities.add(identity)
        descriptions = node.xpath(
            ".//*[@data-test='bottom-caption'] | .//*[contains(concat(' ',normalize-space(@class),' '),' c-article-supplementary__description ')]"
        )
        caption = paragraphs(descriptions[0]) if descriptions else None
        locator = (
            node.get("id")
            or next(iter(node.xpath("./figcaption//*[@id]/@id")), None)
            or label
        )
        page = canonical + "#" + locator
        for link in node.xpath(".//a[@href]"):
            try:
                target = official_url(link.get("href"), canonical)
            except ValueError:
                continue
            if "/figures/" in urlsplit(target).path:
                # Only exact article-local figure links, not related articles.
                if urlsplit(target).path.startswith(
                    urlsplit(canonical).path + "/figures/"
                ):
                    page = target
                    break
        credits = node.xpath(
            ".//*[@data-test='credit-line'] | .//*[contains(@class,'credit-line')]"
        )
        credit = "\n".join(text(c) for c in credits) or None
        figures.append(
            HtmlFigure(
                label,
                category,
                ordinal,
                heading,
                caption,
                locator,
                page,
                "full_on_article_page" if caption else "title_only",
                resource_links(node, canonical, doi),
                credit,
            )
        )
    candidates = []
    for value in doc.xpath("//meta[@property='og:image']/@content"):
        try:
            candidate = official_url(value, canonical, media=True)
        except ValueError:
            continue
        candidates.append(
            {
                "url": candidate,
                "status": "candidate_needs_review",
                "reason": "social_image_is_not_graphical_abstract_evidence",
            }
        )
    figures.sort(
        key=lambda f: (
            {"graphical_abstract": 0, "main": 1, "extended_data": 2}[f.category],
            f.ordinal,
        )
    )
    return HtmlArticle(
        doi,
        canonical,
        title,
        abstract,
        meta("citation_journal_title"),
        meta("citation_online_date") or meta("citation_publication_date"),
        license_url,
        license_text,
        figures,
        candidates,
    )


def parse_detail(raw: bytes, url: str, article: HtmlArticle, figure: HtmlFigure):
    """Read an explicitly linked, permitted figure page; enforce article/label binding."""
    official_url(url, article.url)
    if not urlsplit(url).path.startswith(urlsplit(article.url).path + "/figures/"):
        raise ValueError("figure_page_outside_article")
    doc = document(raw)
    primary_doi(doc, article.doi)
    labels = doc.xpath("//figcaption")
    headings = doc.xpath("//h1")
    relevant = next(
        (
            x
            for x in labels + headings
            if label_parts(text(x), x)
            and label_parts(text(x), x)[:2] == (figure.category, figure.label)
        ),
        None,
    )
    if relevant is None:
        raise ValueError("figure_page_label_mismatch")
    containers = relevant.xpath("ancestor::figure[1]")
    if containers:
        scope = containers[0]
    else:
        # Springer satellite pages put the label in an article header and one figure below it.
        owning_articles = relevant.xpath("ancestor::article[1]")
        owned = owning_articles[0].xpath(".//figure") if owning_articles else []
        if len(owned) == 1:
            containers = owned
        # Otherwise require a uniquely bound figure content container.
        content = containers or relevant.xpath(
            "following-sibling::*[contains(@class,'figure-content')][1]"
        )
        if not content:
            content = doc.xpath(
                "//*[contains(concat(' ',normalize-space(@class),' '),' c-article-section__figure-content ')]"
            )
        if len(content) != 1:
            raise ValueError("ambiguous_figure_page_container")
        scope = content[0]
    descriptions = scope.xpath(
        ".//*[@data-test='bottom-caption'] | .//*[contains(concat(' ',normalize-space(@class),' '),' c-article-section__figure-description ')]"
    )
    if not descriptions:
        described = {
            x
            for img in scope.xpath(".//img[@aria-describedby]")
            for x in img.get("aria-describedby").split()
        }
        descriptions = [x for x in doc.xpath("//*[@id]") if x.get("id") in described]
    caption = paragraphs(descriptions[0]) if len(descriptions) == 1 else None
    if (
        figure.caption
        and caption
        and " ".join(figure.caption.split()) != " ".join(caption.split())
    ):
        raise ValueError("figure_page_caption_conflict")
    resources = resource_links(scope, url, article.doi)
    return resources, caption
