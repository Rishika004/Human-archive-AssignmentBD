"""LLM seam. Claude (Anthropic SDK) if ANTHROPIC_API_KEY is set, else Gemini.

All extraction goes through `json()` with a pydantic schema (structured outputs), so callers
never parse free text.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Protocol, TypeVar

from pydantic import BaseModel

from bdagent.settings import Settings

T = TypeVar("T", bound=BaseModel)

CLAUDE_MODEL = os.environ.get("BDAGENT_CLAUDE_MODEL", "claude-opus-5-5")
def default_gemini_model() -> str:
    # Flash-lite: the regular flash model allows only 20 free requests a day; lite has its own, larger allowance.
    return os.environ.get("BDAGENT_GEMINI_MODEL", "gemini-3.5-flash-lite")


GEMINI_MODEL = default_gemini_model()


class ConfigError(Exception):
    pass


class LLMRefused(Exception):
    pass


class DailyLimitReached(Exception):
    """The provider's daily quota is used up: retrying today cannot help, so stop at once."""


class LLM(Protocol):
    usage: dict[str, int]

    def json(self, system: str, prompt: str, schema: type[T]) -> T: ...

    def text(self, system: str, prompt: str) -> str: ...


class ClaudeLLM:
    def __init__(self, api_key: str, model: str = CLAUDE_MODEL):
        import anthropic

        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def _common(self, system: str, prompt: str) -> dict:
        return dict(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low"},  # simple extraction and short drafts
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

    def _track(self, resp) -> None:
        self.usage["input_tokens"] += resp.usage.input_tokens or 0
        self.usage["output_tokens"] += resp.usage.output_tokens or 0
        if resp.stop_reason == "refusal":
            raise LLMRefused(f"Model declined the request: {getattr(resp, 'stop_details', None)}")

    def json(self, system: str, prompt: str, schema: type[T]) -> T:
        resp = self.client.beta.messages.parse(output_format=schema, **self._common(system, prompt))
        self._track(resp)
        return resp.parsed_output

    def text(self, system: str, prompt: str) -> str:
        resp = self.client.beta.messages.create(**self._common(system, prompt))
        self._track(resp)
        return "".join(b.text for b in resp.content if b.type == "text").strip()


class GeminiLLM:
    def __init__(self, api_key: str, model: str = GEMINI_MODEL):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.usage = {"input_tokens": 0, "output_tokens": 0}
        self.sleep = time.sleep

    RETRY_CODES = (429, 500, 502, 503, 504)
    BACKOFF = (5, 15, 30, 60, 90)  # free-tier per-minute limits need up to a minute

    def _generate(self, **kw):
        from google.genai import errors

        for wait in (*self.BACKOFF, None):
            try:
                return self.client.models.generate_content(**kw)
            except errors.APIError as exc:
                text = str(exc)
                if getattr(exc, "code", None) == 429 and "PerDay" in text:
                    limit = re.search(r"limit: (\d+)", text)
                    other = "gemini-3.5-flash" if "lite" in self.model else "gemini-3.5-flash-lite"
                    raise DailyLimitReached(
                        f"Daily free limit reached for {self.model}"
                        + (f" ({limit.group(1)} requests a day)" if limit else "")
                        + ". It resets at midnight Pacific time. Try another model with "
                        f"BDAGENT_GEMINI_MODEL (e.g. {other}) or a billed key, then resume.") from exc
                if wait is None or getattr(exc, "code", None) not in self.RETRY_CODES:
                    raise
                self.sleep(wait)

    _usage_lock = threading.Lock()
    # Page reading and short drafts are simple tasks: low thinking answers in a few seconds instead of ~15.
    THINKING = os.environ.get("BDAGENT_GEMINI_THINKING", "low").upper()

    def _config(self, **kw):
        from google.genai import types

        return types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_level=self.THINKING), **kw)

    def _track(self, resp) -> None:
        meta = getattr(resp, "usage_metadata", None)
        if meta:
            with self._usage_lock:
                self.usage["input_tokens"] += meta.prompt_token_count or 0
                self.usage["output_tokens"] += meta.candidates_token_count or 0

    def json(self, system: str, prompt: str, schema: type[T]) -> T:
        from google.genai import types

        resp = self._generate(
            model=self.model,
            contents=prompt,
            config=self._config(
                system_instruction=system, response_mime_type="application/json", response_schema=schema
            ),
        )
        self._track(resp)
        if resp.parsed is not None:
            return resp.parsed if isinstance(resp.parsed, schema) else schema.model_validate(resp.parsed)
        return schema.model_validate_json(resp.text)

    def text(self, system: str, prompt: str) -> str:
        from google.genai import types

        resp = self._generate(
            model=self.model, contents=prompt, config=self._config(system_instruction=system)
        )
        self._track(resp)
        return (resp.text or "").strip()


class Throttled:
    """Spaces live LLM calls to stay under a requests-per-minute limit (e.g. a free tier)."""

    def __init__(self, llm, rpm: int, *, clock=time.monotonic, sleep=time.sleep):
        self.llm, self.gap, self.clock, self.sleep = llm, 60.0 / rpm, clock, sleep
        self.next_slot: float | None = None
        self._lock = threading.Lock()

    @property
    def usage(self):
        return getattr(self.llm, "usage", {})

    def _wait(self) -> None:
        # Each caller (from any thread) reserves the next free slot, then sleeps outside the lock.
        with self._lock:
            now = self.clock()
            start = now if self.next_slot is None else max(now, self.next_slot)
            self.next_slot = start + self.gap
        if start > now:
            self.sleep(round(start - now, 3))

    def json(self, system: str, prompt: str, schema):
        self._wait()
        return self.llm.json(system, prompt, schema)

    def text(self, system: str, prompt: str) -> str:
        self._wait()
        return self.llm.text(system, prompt)


def get_llm(settings: Settings) -> LLM:
    if settings.anthropic_api_key:
        return ClaudeLLM(settings.anthropic_api_key)
    if settings.gemini_api_key:
        return GeminiLLM(settings.gemini_api_key)
    raise ConfigError("Set ANTHROPIC_API_KEY or GEMINI_API_KEY in .env — run `bdagent doctor` to see what's missing.")
