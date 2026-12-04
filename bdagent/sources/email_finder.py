"""Email guesses checked only by whether the domain accepts mail (MX). No SMTP probing."""
from __future__ import annotations

import re
import unicodedata

import httpx

GENERIC = re.compile(r"^(info|contact|hello|support|care|sales|service|enquiry|enquiries|admin|office|help)@", re.I)


def _ascii(word: str) -> str:
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode().lower())


def guess_emails(name: str, domain: str) -> list[str]:
    parts = [p for p in (_ascii(w) for w in name.split()) if p]
    if not parts:
        return []
    first = parts[0]
    if len(parts) == 1:
        return [f"{first}@{domain}"]
    last = parts[-1]
    return [f"{first}@{domain}", f"{first}.{last}@{domain}", f"{first}{last[0]}@{domain}"]


def has_mx(domain: str, client: httpx.Client | None, store, *, offline: bool = False) -> bool:
    key = "mx:" + domain
    hit = store.page(key)
    if hit is not None:
        return hit == "1"
    if offline or client is None:
        return False
    try:
        r = client.get("https://dns.google/resolve", params={"name": domain, "type": "MX"}, timeout=10)
        ok = r.status_code == 200 and any(a.get("type") == 15 for a in r.json().get("Answer", []))
    except (httpx.HTTPError, ValueError):
        return False  # do not cache network failures
    store.cache_page(key, "1" if ok else "0")
    return ok


def is_generic(email: str) -> bool:
    return bool(GENERIC.match(email))
