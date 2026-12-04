"""Fetch web pages as visible text, cached in the store so the verifier can re-read them later."""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from bdagent.db import Store

USER_AGENT = "Mozilla/5.0 (compatible; bdagent/0.1; business research)"
_SKIP = {"script", "style", "noscript", "svg", "template"}
_BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "section", "footer", "header", "address"}
_SUBPAGE = re.compile(r"about|contact|team|location|branch|store|career|leadership|management|founder", re.I)


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        if tag in _BLOCK:
            self.parts.append("\n")
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in _SKIP and self._skip:
            self._skip -= 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _parse(html: str) -> _TextParser:
    p = _TextParser()
    try:
        p.feed(html)
    except Exception:  # malformed HTML: keep what was parsed
        pass
    return p


def html_to_text(html: str) -> str:
    text = "".join(_parse(html).parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def site_pages(home_url: str, html: str, limit: int = 6) -> list[str]:
    host = urlparse(home_url).netloc.lower().removeprefix("www.")
    out: list[str] = []
    for href in _parse(html).links:
        url = urljoin(home_url, href).split("#")[0]
        u = urlparse(url)
        if u.scheme not in ("http", "https") or u.netloc.lower().removeprefix("www.") != host:
            continue
        if _SUBPAGE.search(u.path) and url not in out and url.rstrip("/") != home_url.rstrip("/"):
            out.append(url)
        if len(out) >= limit:
            break
    return out


def fetch_page(url: str, store: Store, client: httpx.Client, *, offline: bool = False, run_id: str | None = None) -> str:
    """Visible text of `url` ("" if unreachable). Cached; offline mode reads only the cache."""
    cached = store.page(url)
    if cached is not None or offline:
        return cached or ""
    text, links = "", []
    try:
        r = client.get(url, headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True)
    except httpx.HTTPError:
        return ""  # network trouble: not cached, so a later run tries again
    if r.status_code == 429 or r.status_code >= 500:
        return ""
    if r.status_code == 200 and "html" in r.headers.get("content-type", "text/html"):
        text = html_to_text(r.text)
        links = site_pages(str(r.url), r.text)
    store.cache_page(url, text)
    store.cache_page("links:" + url, json.dumps(links))
    if run_id:
        store.bump_counter(run_id, "pages_fetched")
    return text


def cached_links(url: str, store: Store) -> list[str]:
    raw = store.page("links:" + url)
    return json.loads(raw) if raw else []
