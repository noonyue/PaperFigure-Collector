"""Bounded public HTML/media transport with explicit hosts and robots rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit, unquote, parse_qs

import requests

from html_springer import official_url, ARTICLE_HOSTS, MEDIA_HOSTS

USER_AGENT = "PaperFigure-Collector/0.4 (public figure metadata; local research)"
LIMITS = {
    "robots": 256 * 1024,
    "article": 8 * 1024 * 1024,
    "figure_page": 8 * 1024 * 1024,
    "image": 64 * 1024 * 1024,
}


class HtmlAccessError(RuntimeError):
    def __init__(self, code: str, url: str):
        self.code, self.url = code, url
        super().__init__(code)


@dataclass(frozen=True)
class Fetched:
    data: bytes
    url: str
    content_type: str
    sha256: str


def is_pdf_url(url):
    p = urlsplit(url)
    return unquote(p.path).lower().endswith(".pdf") or any(
        v.lower() == "pdf"
        for k, values in parse_qs(p.query).items()
        if k.lower() in {"format", "as", "type"}
        for v in values
    )


def robots_normalized(value):
    unreserved = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~"

    def char(m):
        decoded = chr(int(m[0][1:], 16))
        return decoded if decoded in unreserved else m[0].upper()

    return re.sub(r"%[0-9a-fA-F]{2}", char, value)


def robots_allowed(body: str, url: str, product: str = "PaperFigure-Collector") -> bool:
    """RFC-style wildcard/$ and longest-rule precedence; generic groups do not override specifics."""
    groups = []
    agents, rules = [], []
    had_rule = False
    for line in body.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (x.strip() for x in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if had_rule:
                groups.append((agents, rules))
                agents, rules, had_rule = [], [], False
            agents.append(value.lower())
        elif key in {"allow", "disallow"} and agents:
            rules.append((key == "allow", value))
            had_rule = True
    groups.append((agents, rules))
    matches = []
    for names, group in groups:
        specificity = max(
            (
                0 if n == "*" else len(n)
                for n in names
                if n == "*" or n in product.lower()
            ),
            default=-1,
        )
        if specificity >= 0:
            matches.append((specificity, group))
    if not matches:
        return True
    best = max(s for s, _ in matches)
    p = urlsplit(url)
    path = robots_normalized(p.path + ("?" + p.query if p.query else ""))
    decisions = []
    for specificity, group in matches:
        if specificity != best:
            continue
        for allow, pattern in group:
            if not pattern:
                continue
            pattern = robots_normalized(pattern)
            anchored = pattern.endswith("$")
            pattern = pattern[:-1] if anchored else pattern
            regex = (
                "^"
                + re.escape(pattern).replace(r"\*", ".*")
                + ("$" if anchored else "")
            )
            if re.search(regex, path):
                decisions.append((len(pattern.replace("*", "")), allow))
    return max(decisions, default=(0, True))[1]


class HtmlTransport:
    def __init__(self, evidence_dir: Path, *, session=None, timeout=(5, 25)):
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.session = session or requests.Session()
        self.timeout = timeout
        self.events = []
        self.robot_cache = {}
        self.blocked_hosts = set()

    def _fetch(self, url: str, kind: str) -> Fetched:
        """No hidden retries, login, bearer tokens, browser impersonation or PDF requests."""
        host = urlsplit(url).hostname
        if host not in ARTICLE_HOSTS | MEDIA_HOSTS:
            raise HtmlAccessError("unsupported_official_host", url)
        if host in self.blocked_hosts:
            raise HtmlAccessError("host_access_stopped", url)
        if is_pdf_url(url):
            raise HtmlAccessError("pdf_not_requested", url)
        current = url
        for hop in range(5):
            if is_pdf_url(current):
                raise HtmlAccessError("pdf_not_requested", current)
            host = urlsplit(current).hostname
            if host in self.blocked_hosts:
                raise HtmlAccessError("host_access_stopped", current)
            # A redirect never escapes the original role's host allowlist.
            official_url(current, current, media=host in MEDIA_HOSTS)
            try:
                response = self.session.get(
                    current,
                    timeout=self.timeout,
                    allow_redirects=False,
                    stream=True,
                    headers={"User-Agent": USER_AGENT},
                )
            except requests.RequestException as error:
                raise HtmlAccessError(type(error).__name__, current) from error
            with response:
                status = response.status_code
                if status in {301, 302, 303, 307, 308}:
                    location = urljoin(current, response.headers.get("Location", ""))
                    target = urlsplit(location)
                    if is_pdf_url(location):
                        raise HtmlAccessError("pdf_redirect_rejected", location)
                    if (
                        not response.headers.get("Location")
                        or target.hostname not in ARTICLE_HOSTS | MEDIA_HOSTS
                        or re.search(
                            r"/(?:login|authorize|auth|challenge|captcha)(?:/|$)",
                            target.path,
                            re.I,
                        )
                    ):
                        raise HtmlAccessError("login_or_external_redirect", current)
                    official_url(location, current, media=kind == "image")
                    # Check target robots before making the redirected content request.
                    if kind != "robots" and not self.allowed(location):
                        raise HtmlAccessError("robots_disallowed", location)
                    current = location
                    continue
                if status in {401, 403, 429}:
                    self.blocked_hosts.add(host)
                    raise HtmlAccessError("http_" + str(status), current)
                if kind == "robots" and status in {404, 410}:
                    return Fetched(b"", current, "text/plain", sha256(b"").hexdigest())
                if status != 200:
                    raise HtmlAccessError("http_" + str(status), current)
                mime = (
                    response.headers.get("Content-Type", "")
                    .split(";", 1)[0]
                    .lower()
                    .strip()
                )
                if mime == "application/pdf":
                    raise HtmlAccessError("pdf_response_rejected", current)
                if kind == "image" and not mime.startswith("image/"):
                    raise HtmlAccessError("non_image_response", current)
                if kind in {"article", "figure_page"} and mime not in {
                    "text/html",
                    "application/xhtml+xml",
                }:
                    raise HtmlAccessError("non_html_response", current)
                length = response.headers.get("Content-Length", "")
                if length.isdigit() and int(length) > LIMITS[kind]:
                    raise HtmlAccessError("response_size_limit", current)
                data = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > LIMITS[kind]:
                        raise HtmlAccessError("response_size_limit", current)
                raw = bytes(data)
                if kind in {"article", "figure_page", "robots"} and re.search(
                    rb"<title[^>]*>\s*(?:Just a moment|Checking your browser|Access Denied)|"
                    rb'<form[^>]+id=["\'](?:challenge-form|captcha-form)',
                    raw,
                    re.I,
                ):
                    self.blocked_hosts.add(host)
                    raise HtmlAccessError("challenge_page", current)
                if (
                    kind == "robots"
                    and mime not in {"text/plain", "text/robots"}
                    and raw.strip()
                ):
                    raise HtmlAccessError("robots_response_not_text", current)
                return Fetched(raw, current, mime, sha256(raw).hexdigest())
        raise HtmlAccessError("redirect_limit", current)

    def allowed(self, url: str) -> bool:
        host = urlsplit(url).hostname
        if host in self.blocked_hosts:
            return False
        if host not in self.robot_cache:
            robots = "https://" + host + "/robots.txt"
            try:
                fetched = self._fetch(robots, "robots")
                self.robot_cache[host] = fetched.data.decode("utf8", errors="replace")
                self._record(robots, "robots", fetched=fetched)
            except HtmlAccessError as error:
                self._record(robots, "robots", error=error.code)
                self.robot_cache[host] = None
        body = self.robot_cache[host]
        return body is not None and robots_allowed(body, url)

    def _record(self, url, kind, *, fetched=None, error=None):
        event = {
            "url": url,
            "kind": kind,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        if fetched:
            event.update(
                final_url=fetched.url, bytes=len(fetched.data), sha256=fetched.sha256
            )
            if kind != "image":
                name = sha256(url.encode()).hexdigest() + (
                    ".txt" if kind == "robots" else ".html"
                )
                (self.evidence_dir / name).write_bytes(fetched.data)
                event["evidence_file"] = name
        if error:
            event["error"] = error
        self.events.append(event)

    def get(self, url: str, kind: str) -> Fetched:
        if kind not in {"article", "figure_page", "image"}:
            raise ValueError("unsupported_request_kind")
        official_url(url, url, media=kind == "image")
        try:
            if urlsplit(url).hostname in self.blocked_hosts:
                raise HtmlAccessError("host_access_stopped", url)
            if not self.allowed(url):
                raise HtmlAccessError(
                    (
                        "robots_unavailable"
                        if self.robot_cache.get(urlsplit(url).hostname) is None
                        else "robots_disallowed"
                    ),
                    url,
                )
            fetched = self._fetch(url, kind)
            self._record(url, kind, fetched=fetched)
            return fetched
        except HtmlAccessError as error:
            self._record(url, kind, error=error.code)
            raise
