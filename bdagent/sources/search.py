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
