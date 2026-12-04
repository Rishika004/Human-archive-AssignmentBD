"""Google search through Serper.dev (2,500 free queries)."""
from __future__ import annotations

import httpx

SERPER_URL = "https://google.serper.dev/search"


def serper(query: str, api_key: str, client: httpx.Client, num: int = 10) -> list[dict]:
    """Return organic results as {title, link, snippet}. Raises httpx.HTTPStatusError on failure."""
    r = client.post(SERPER_URL, json={"q": query, "num": num, "gl": "in"},
                    headers={"X-API-KEY": api_key}, timeout=20)
    r.raise_for_status()
    return [{"title": o.get("title", ""), "link": o.get("link", ""), "snippet": o.get("snippet", "")}
            for o in r.json().get("organic", [])]


def cached_serper(query: str, api_key: str | None, client, store, *, offline: bool = False,
                  run_id: str | None = None) -> list[dict]:
    """serper() with results kept in the page cache, so offline replays see the same answers."""
    import json

    key = "serper:" + query
    hit = store.page(key)
    if hit is not None:
        return json.loads(hit)
    if offline or not api_key:
        return []
    try:
        res = serper(query, api_key, client)
    except httpx.HTTPStatusError as exc:
        from .places import QuotaError

        if exc.response.status_code in (401, 402, 403, 429):
            raise QuotaError(f"Serper refused the search ({exc.response.status_code}): check credits/key") from exc
        raise
    store.cache_page(key, json.dumps(res))
    if run_id:
        store.bump_counter(run_id, "serper_calls")
    return res
