"""Hunter.io Domain Search: emails Hunter has seen published on web pages, with the pages they were on.

Free plan: 50 credits a month, 1 credit per email returned (none if nothing is found), at most 10 results per
search. We ask only for personal emails Hunter *found* (never its pattern guesses) and keep only those still on
at least one page. Results are cached, so the same domain never costs credits twice.
"""
from __future__ import annotations

import json

import httpx

HUNTER_URL = "https://api.hunter.io/v2/domain-search"
LIMIT = 5  # emails per domain: enough for the owner and a backup, and kind to 50 credits a month


class HunterLimit(Exception):
    """Out of credits, rate-limited or a bad key: stop asking Hunter for the rest of the run."""


def hunter_emails(domain: str, api_key: str, client: httpx.Client, store, *, offline: bool = False,
                  run_id: str | None = None) -> list[dict]:
    """[{email, first_name, last_name, position, sources: [page urls still showing it]}]."""
    key = "hunter:" + domain
    hit = store.page(key)
    if hit is not None:
        return json.loads(hit)
    if offline or not api_key:
        return []
    r = client.get(HUNTER_URL, params={"domain": domain, "api_key": api_key, "type": "personal",
                                       "provenance": "found", "limit": LIMIT}, timeout=20)
    if r.status_code in (401, 403, 429):
        raise HunterLimit(f"Hunter refused the search ({r.status_code}): out of credits, rate limit or bad key")
    r.raise_for_status()
    out = []
    for e in r.json().get("data", {}).get("emails", []):
        pages = [s["uri"] for s in e.get("sources", []) if s.get("still_on_page") and s.get("uri")]
        if e.get("value") and e.get("provenance", "found") == "found" and pages:
            out.append({"email": e["value"].lower(), "first_name": e.get("first_name") or "",
                        "last_name": e.get("last_name") or "", "position": e.get("position") or "",
                        "sources": pages})
    store.cache_page(key, json.dumps(out))
    if run_id:
        store.bump_counter(run_id, "hunter_calls")
    return out
