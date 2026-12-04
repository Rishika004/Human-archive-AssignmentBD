"""Record-and-replay caches, so `--offline` reruns a past run with no keys and no network."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .sources.places import text_search


class OfflineMiss(Exception):
    """Offline mode needed something that was never cached."""


class CachedLLM:
    def __init__(self, llm, store, *, offline: bool = False):
        self.llm, self.store, self.offline = llm, store, offline

    @property
    def usage(self):
        return getattr(self.llm, "usage", {}) if self.llm is not None else {}

    def _key(self, *parts: str) -> str:
        return "llm:" + hashlib.sha256("\x00".join(parts).encode()).hexdigest()

    def _need_live(self, what: str):
        if self.offline or self.llm is None:
            raise OfflineMiss(f"offline: no cached LLM answer for this {what}")

    def json(self, system: str, prompt: str, schema):
        key = self._key("json", schema.__name__, system, prompt)
        hit = self.store.page(key)
        if hit is not None:
            return schema.model_validate_json(hit)
        self._need_live(schema.__name__)
        out = self.llm.json(system, prompt, schema)
        self.store.cache_page(key, out.model_dump_json())
        return out

    def text(self, system: str, prompt: str) -> str:
        key = self._key("text", system, prompt)
        hit = self.store.page(key)
        if hit is not None:
            return hit
        self._need_live("text")
        out = self.llm.text(system, prompt)
        self.store.cache_page(key, out)
        return out


def cached_search(store, *, offline: bool = False, search=text_search):
    def run(query: str, api_key: str, client) -> list[dict]:
        key = "places:" + query
        hit = store.page(key)
        if hit is not None:
            return json.loads(hit)
        if offline:
            return []
        res = search(query, api_key, client)
        store.cache_page(key, json.dumps(res))
        return res
    return run


def export_cache(store, path: Path) -> int:
    pages = store.all_pages()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(pages, ensure_ascii=False, indent=0), encoding="utf-8")
    return len(pages)


def import_cache(store, path: Path) -> int:
    pages = json.loads(Path(path).read_text(encoding="utf-8"))
    for url, text in pages.items():
        store.cache_page(url, text)
    return len(pages)
