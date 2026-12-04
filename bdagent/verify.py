"""Stage 4: the rule-based gate. No LLM here.

Each fact's quote must really appear on the page it claims to come from (fuzzy match on cached
text). A person counts as verified only when two different kinds of source name them.
Anything that fails is dropped, never kept as a guess.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Literal
from urllib.parse import urlparse

import httpx
from rapidfuzz import fuzz

from .models import Contact, Run

_HONORIFIC = re.compile(r"\b(mr|mrs|ms|dr|sh|shri|smt|ji)\b")


def normalise_text(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^\w\s]", " ", s)
    s = _HONORIFIC.sub(" ", s)
    return " ".join(s.split())


def quote_supported(quote: str, page_text: str, threshold: int = 90) -> bool:
    q, p = normalise_text(quote), normalise_text(page_text)
    if len(q) < 3 or not p:
        return False
    if q in p:
        return True
    return fuzz.partial_ratio(q, p) >= threshold


def source_type(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "zaubacorp" in host or "mca.gov.in" in host or "tofler" in host:
        return "mca"
    if "linkedin.com" in host:
        return "linkedin"
    if "google." in host and "/maps" in url or "maps.google" in host:
        return "maps"
    return "website"


def person_confidence(name: str, sources: list[str]) -> Literal["verified", "single_source", "dropped"]:
    kinds = {source_type(u) for u in sources}
    return "verified" if len(kinds) >= 2 else "single_source" if kinds else "dropped"


def linkedin_ok(url: str, name: str, client: httpx.Client | None, store, *, offline: bool = False) -> bool:
    """Profile must exist and its title must carry the person's name.

    LinkedIn answers scripts with 999; then we trust the Google result title we cached for it.
    """
    cached = store.page(url) or ""
    if not quote_supported(name, cached):
        return False
    if offline or client is None:
        return True
    try:
        r = client.get(url, timeout=10, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
    except httpx.HTTPError:
        return True  # network trouble is not evidence the profile is gone
    return r.status_code != 404


def _same_person(a: str, b: str) -> bool:
    return fuzz.token_sort_ratio(normalise_text(a), normalise_text(b)) >= 90


def verify(run: Run, store, settings, client: httpx.Client | None, *, threshold: int = 90,
           offline: bool = False) -> dict[str, int]:
    counts = {"verified": 0, "needs_review": 0, "rejected": 0}
    for b in store.businesses(run.id):
        if b.status == "rejected" and "verify" not in b.stage_done:
            counts["rejected"] += 1
            continue
        # 1. every fact's quote against its cached page
        checked = []
        for e in store.evidence(b.id):
            if e.field != "listing":
                page = store.page(e.source_url) or ""
                ok = quote_supported(e.quote, page, threshold)
                if ok and e.field == "person":
                    ok = quote_supported(e.value.split("|")[0], e.quote, threshold)
                e = e.model_copy(update={"verified": ok})
            checked.append(e)
        store.replace_evidence(b.id, checked)
        people = [e for e in checked if e.field == "person" and e.verified]
        good_emails = {e.value.lower() for e in checked if e.field == "email" and e.verified}

        # 2. contacts: keep only people backed by verified evidence
        survivors: list[Contact] = []
        for c in sorted(store.contacts(b.id), key=lambda c: c.role != "primary"):
            sources = list(dict.fromkeys(e.source_url for e in people if _same_person(e.value.split("|")[0], c.name)))
            if c.linkedin_url and (c.linkedin_url not in sources or
                                   not linkedin_ok(c.linkedin_url, c.name, client, store, offline=offline)):
                sources = [s for s in sources if s != c.linkedin_url]
                c.linkedin_url = None
            c.sources, c.confidence = sources, person_confidence(c.name, sources)
            if c.confidence == "dropped":
                continue
            if c.email_status == "found" and c.email and c.email.lower() not in good_emails:
                c.email, c.email_status = None, "none"
            survivors.append(c)
        store.delete_contacts(b.id)
        for c, role in zip(survivors, ("primary", "backup")):
            c.role = role
            store.upsert_contact(c)

        # 3. business status
        site = store.page(b.website) if b.website else ""
        city_word = b.city.split()[0]
        real = bool(b.place_id) or (quote_supported(b.name, site or "") and quote_supported(city_word, site or ""))
        if not real:
            b.status, b.reject_reason = "rejected", "could not confirm the business exists"
        elif not survivors:
            b.status, b.reject_reason = "needs_review", b.reject_reason or "no named decision-maker found"
            if b.reject_reason == "no readable website":
                b.reject_reason = "no readable website; no named decision-maker found"
        else:
            b.status, b.reject_reason = "verified", None
        counts[b.status] += 1
        if "verify" not in b.stage_done:
            b.stage_done.append("verify")
        store.upsert_business(b)
    return counts
