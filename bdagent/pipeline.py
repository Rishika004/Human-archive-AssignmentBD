"""Runs the stages in order over one SQLite file. Every stage skips work already done, so
`bdagent run --resume <run_id>` picks up where a failure stopped."""
from __future__ import annotations

import time
from pathlib import Path

import httpx

from .cache import CachedLLM, OfflineMiss, cached_search
from .contacts import find_contacts
from .db import Store
from .discover import discover
from .draft import draft_all
from .enrich import enrich
from .llm import ConfigError, DailyLimitReached, LLMRefused, get_llm
from .models import Run
from .profile import generate_profile, load_profile, save_profile, summarise_profile
from .rank import rank
from .review import review
from .sheet import publish_sheet, write_csv
from .sources.places import QuotaError, text_search
from .verify import verify

RECOVERABLE: tuple[type[BaseException], ...] = (QuotaError, httpx.HTTPError, LLMRefused, ConfigError, OfflineMiss,
                                                DailyLimitReached)
import pydantic

RECOVERABLE += (pydantic.ValidationError,)
try:
    import anthropic

    RECOVERABLE += (anthropic.APIError,)
except ImportError:  # pragma: no cover
    pass
try:
    from google.genai import errors as _genai_errors

    RECOVERABLE += (_genai_errors.APIError,)
except ImportError:  # pragma: no cover
    pass


class StageError(Exception):
    def __init__(self, stage: str, message: str, business_id: str | None = None, url: str | None = None,
                 retry_cmd: str | None = None):
        super().__init__(message)
        self.stage, self.message, self.business_id, self.url, self.retry_cmd = stage, message, business_id, url, retry_cmd

    def __str__(self) -> str:
        return (f"Stage '{self.stage}' failed: {self.message}\n"
                f"  business: {self.business_id or '-'}\n  url: {self.url or '-'}\n"
                f"  retry: {self.retry_cmd or '-'}")


def _failing_business(store, run_id: str, stage: str) -> str | None:
    for b in store.businesses(run_id):
        if stage not in b.stage_done and b.status != "rejected":
            return b.id
    return None


def _url_of(exc: BaseException) -> str | None:
    req = getattr(exc, "request", None)
    try:
        return str(req.url) if req is not None else None
    except Exception:  # noqa: BLE001
        return None


def _batches(pool: list, size: int):
    """Best candidates first: a website (more to check), then most reviews and sites. Rejected ones are skipped."""
    order = sorted((b for b in pool if b.status != "rejected"),
                   key=lambda b: (not b.website, -(b.review_count or 0), -b.num_sites))
    for i in range(0, len(order), size):
        yield order[i:i + size]


def run_pipeline(industry: str, city: str, target: int, settings, config, *, resume: str | None = None,
                 offline: bool = False, yes: bool = False, send: bool = False, live: bool = False,
                 voice_note: bool = False, handoff: str | None = None, auto_approve: bool = False,
                 llm=None, search=None, client: httpx.Client | None = None, store: Store | None = None,
                 profiles_dir: str = "profiles", out_dir: str = "output", echo=print,
                 on_stage=None) -> Run | None:
    store = store or Store(settings.db_path)
    if resume:
        run = store.get_run(resume)
        industry, city = run.industry, run.city
    cities = [c.strip() for c in city.split(",") if c.strip()]

    raw_llm = llm
    if raw_llm is None and not offline:
        raw_llm = get_llm(settings)
        if config.llm_requests_per_minute:
            from .llm import Throttled

            raw_llm = Throttled(raw_llm, config.llm_requests_per_minute)
    cllm = CachedLLM(raw_llm, store, offline=offline)

    profile = load_profile(industry, profiles_dir)
    if profile is None:
        if offline:
            raise StageError("profile", f"no profile for '{industry}' and offline mode cannot generate one")
        profile = generate_profile(industry, cities, cllm)
        path = save_profile(profile, profiles_dir)
        echo(summarise_profile(profile))
        if not yes:
            echo(f"\nNew profile written to {path}. Check it, then rerun with --yes to search.")
            return None
    missing = [c for c in cities if c not in profile.localities]
    if missing:
        echo(f"Note: profile has no localities for {', '.join(missing)}; searching the whole city.")

    if not resume:
        run = store.create_run(industry, ", ".join(cities) if len(cities) > 1 else cities[0])
        echo(f"Run {run.id} started. If anything stops it: bdagent run --resume {run.id}")
    if handoff:
        if handoff != "callflow":
            raise StageError("setup", f"unknown --handoff '{handoff}' (only 'callflow' is supported)")
        store.set_counter(run.id, "handoff", "callflow")
    retry = f"bdagent run --resume {run.id}" + (" --offline" if offline else "")
    search_fn = cached_search(store, offline=offline, search=search or text_search)
    own_client = client is None
    client = client or httpx.Client(follow_redirects=True)

    notify = on_stage or (lambda name, status, info: None)  # progress for the UI
    announced: set[str] = set()

    def stage(name: str, fn):
        t0 = time.monotonic()
        if name not in announced:  # enrich/contacts/verify run once per batch; report them once
            announced.add(name)
            notify(name, "start", {})
        try:
            out = fn()
        except RECOVERABLE as exc:
            notify(name, "error", {"message": str(exc) or type(exc).__name__})
            raise StageError(name, str(exc) or type(exc).__name__, _failing_business(store, run.id, name),
                             _url_of(exc), retry) from exc
        finally:
            store.bump_counter(run.id, f"seconds_{name}", round(time.monotonic() - t0, 2))
        notify(name, "progress", {"seconds": round(time.monotonic() - t0, 2)})
        return out

    def finish(name: str) -> None:
        if name in announced:
            notify(name, "done", {"seconds": float(store.get_run(run.id).counters.get(f"seconds_{name}", 0.0))})

    try:
        per_city = max(config.candidate_pool // max(len(cities), 1), 1)
        for c in cities:
            key = f"discovered:{c}"
            if not store.get_run(run.id).counters.get(key):
                stage("discover", lambda c=c: discover(run, c, profile, store, settings, client, per_city, search=search_fn))
                store.set_counter(run.id, key, 1)
        w = max(config.workers, 1)
        for batch in _batches(store.businesses(run.id), max(config.batch_size, 1)):
            if sum(b.status == "verified" for b in store.businesses(run.id)) >= target:
                break  # enough rows already: leave the rest of the pool unchecked
            ids = {b.id for b in batch}
            stage("enrich", lambda: enrich(run, profile, store, settings, cllm, client, offline=offline,
                                           workers=w, only=ids))
            stage("contacts", lambda: find_contacts(run, profile, store, settings, client, offline=offline,
                                                    workers=w, only=ids))
            stage("verify", lambda: verify(run, store, settings, client, threshold=config.verify_threshold,
                                           offline=offline, profile=profile, only=ids))
        for name in ("discover", "enrich", "contacts", "verify"):
            finish(name)
        bs = store.businesses(run.id)
        counts = {s: sum(b.status == s for b in bs) for s in ("verified", "needs_review", "rejected", "candidate")}
        echo(f"Checked: {counts['verified']} verified, {counts['needs_review']} need review, "
             f"{counts['rejected']} rejected" + (f", {counts['candidate']} not checked (target reached)."
                                                 if counts["candidate"] else "."))
        top = stage("rank", lambda: rank(run, profile, store, cllm, target=target))
        finish("rank")
        echo(f"Ranked {len(top)} businesses.")
        if settings.hunter_api_key:
            from . import emails

            n = emails.find_emails(run, store, settings, client, max_lookups=config.hunter_max_lookups,
                                   offline=offline, echo=echo)
            echo(f"Hunter: {n} personal emails confirmed on their pages.")
        write_csv(run, store, Path(out_dir))  # the list is safe on disk before any drafting
        _after_rank(run, profile, store, settings, config, cllm, client, stage, echo, finish=finish, send=send,
                    live=live,
                    voice_note=voice_note, handoff=handoff, auto_approve=auto_approve, offline=offline,
                    out_dir=out_dir)
        csv_path = write_csv(run, store, Path(out_dir))
        echo(f"CSV: {csv_path}")
        if not offline and settings.google_service_account_file and Path(settings.google_service_account_file).exists():
            try:
                echo(f"Sheet: {publish_sheet(store.get_run(run.id), store, settings)}")
            except Exception as exc:  # noqa: BLE001 - the CSV is already written
                echo(f"Sheet not published ({exc}). CSV is complete; fix the Google setup and run: {retry}")
    finally:
        prior = store.get_run(run.id).counters
        for k, v in (cllm.usage or {}).items():
            store.set_counter(run.id, f"llm_{k}", prior.get(f"llm_{k}", 0) + v)
        if raw_llm is not None:
            inner = getattr(raw_llm, "llm", raw_llm)
            store.set_counter(run.id, "llm_provider", "gemini" if "Gemini" in type(inner).__name__ else "claude")
        if own_client:
            client.close()
    return store.get_run(run.id)


def _after_rank(run, profile, store, settings, config, llm, client, stage, echo, **opts) -> None:
    """Draft for every ranked row (fills the sheet's message columns); review and send only with --send."""
    try:
        stage("draft", lambda: draft_all(run, profile, store, settings, llm, voice_note=opts["voice_note"],
                                         workers=max(config.workers, 1)))
        opts["finish"]("draft")
    except StageError as exc:
        if not (opts["offline"] and isinstance(exc.__cause__, OfflineMiss)):
            raise
        echo("Offline: some drafts were not in the cache (different SENDER_* settings?); skipped them.")
    if not opts["send"]:
        echo("Drafts written. Add --send to review and send them (safe mode: to your TEST_* contacts).")
        return
    n = review(run, store, auto_approve=opts["auto_approve"])
    echo(f"Approved {n} messages.")
    _send(run, store, settings, config, client, stage, echo, profile=profile, llm=llm, **opts)


def _send(run, store, settings, config, client, stage, echo, **opts) -> None:
    from .send import send_due

    counts = stage("send", lambda: send_due(run, store, settings, config, live=opts["live"], client=client, echo=echo))
    where = "REAL businesses" if opts["live"] else "your TEST_* contacts (safe mode)"
    echo(f"Sent to {where}: {counts}")
    if opts["voice_note"]:
        from .extras.voice_note import run_voice_notes

        n = stage("voice_note", lambda: run_voice_notes(run, opts["profile"], store, settings, opts["llm"], client,
                                                        live=opts["live"], out_dir=opts["out_dir"], echo=echo))
        echo(f"Voice notes sent to TEST_PHONE: {n}")
