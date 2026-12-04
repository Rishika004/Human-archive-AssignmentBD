"""Company directors from the public MCA register, read through Zauba Corp pages (best effort).

MCA director names are public under a legal duty, which makes them the strongest second source
for a person's name. Zauba often blocks scripts; then we fall back to Google results via Serper.
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from ..models import Evidence
from .search import cached_serper
from .web import cached_links, fetch_page

_ROW = re.compile(r"\b(\d{8})\s+([A-Z][A-Z .'-]{2,60}?)\s+((?:Managing |Whole[- ]?time |Additional |Nominee )?Director)\b", re.I)


def _title(name: str) -> str:
    return " ".join(w.capitalize() for w in name.split())


def parse_directors(text: str, source_url: str) -> list[Evidence]:
    out, seen = [], set()
    for line in text.splitlines():
        for m in _ROW.finditer(line):
            name = _title(m.group(2).strip(" .'-"))
            if name.lower() in seen:
                continue
            seen.add(name.lower())
            role = " ".join(w.capitalize() if w.lower() != "director" else "Director" for w in m.group(3).split())
            out.append(Evidence(field="person", value=f"{name} | {role}", source_url=source_url, quote=line.strip()[:200]))
    return out


def _company_norm(s: str) -> str:
    s = s.lower().replace("pvt.", "private").replace("pvt", "private").replace("ltd.", "limited").replace("ltd", "limited")
    return re.sub(r"[^a-z0-9 ]", " ", s)


def directors_if_match(legal_name: str, text: str, source_url: str) -> list[Evidence]:
    """Directors only if the Zauba page is really about this company."""
    from rapidfuzz import fuzz

    if fuzz.partial_ratio(" ".join(_company_norm(legal_name).split()), " ".join(_company_norm(text).split())) < 95:
        return []
    return parse_directors(text, source_url)


def mca_directors(legal_name: str, store, client, serper_key: str | None, *, offline: bool = False,
                  run_id: str | None = None) -> list[Evidence]:
    search_url = f"https://www.zaubacorp.com/company-search/{quote_plus(legal_name)}"
    fetch_page(search_url, store, client, offline=offline, run_id=run_id)
    candidates = [u for u in cached_links(search_url, store) if "/company/" in u][:1]
    if not candidates:
        hits = cached_serper(f'site:zaubacorp.com "{legal_name}"', serper_key, client, store,
                             offline=offline, run_id=run_id)
        candidates = [h["link"] for h in hits if "zaubacorp.com/company/" in h["link"]][:1]
    for url in candidates:
        text = fetch_page(url, store, client, offline=offline, run_id=run_id)
        found = directors_if_match(legal_name, text, url)
        if found:
            return found
    return []
