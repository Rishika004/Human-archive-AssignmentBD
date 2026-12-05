"""Stage 2: read each business's own website and pull out quoted facts.

Every fact the LLM returns must carry the page it came from and an exact quote. Facts that
point at a page we did not fetch are thrown away here; the verify stage then checks each quote.
"""
from __future__ import annotations

import re

import httpx
from pydantic import BaseModel
from rapidfuzz import fuzz

from .models import Business, Evidence, Run
from .parallel import run_parallel
from .profile import Profile
from .sources.search import cached_serper
from .sources.web import cached_links, fetch_page
from .verify import quote_supported

ALLOWED_FIELDS = {"service", "branch", "team_size", "person", "email", "phone", "legal_name", "locations_page"}
MIN_READABLE = 200
MAX_PAGE_CHARS = 6000

SYSTEM = """You extract facts about one business from the web pages given to you.
Rules:
- Use ONLY the text of the pages below. Never use outside knowledge. Never guess.
- For every fact, copy an exact quote (5-30 words) from the page that states it, and give that page's URL as source_url.
- Allowed fields: service (a repair/service task they do), branch (a branch or outlet location),
  team_size (a number of staff/technicians, digits only), person (format "Name | Title", only real named people
  with a role at this business), email, phone, legal_name (registered company name, e.g. "... Pvt Ltd"),
  locations_page (URL of a page listing their branches).
- If a fact is not on the pages, leave it out. An empty list is a good answer.
- sub_type: which ONE of the business types listed in the prompt this business is, judged from the pages, with
  sub_type_quote: an exact quote (5-30 words) from a page that shows it.
  If it does hands-on repair or servicing work of a kind not in the list (for example printers or cameras),
  answer "other" with a quote showing that work.
  Answer "none" only if the pages show it does NO repair or servicing work at all (for example a clinic, a shop
  that only sells, a manufacturer, or an online service), with the quote that shows what it really does.
  If you cannot tell, leave both empty."""


class Extracted(BaseModel):
    facts: list[Evidence]
    sub_type: str = ""
    sub_type_quote: str = ""


def extract(business: Business, pages: dict[str, str], llm, profile: Profile) -> tuple[list[Evidence], Extracted]:
    body = "\n\n".join(f"=== PAGE {url} ===\n{text[:MAX_PAGE_CHARS]}" for url, text in pages.items())
    prompt = (f"Business: {business.name} ({business.city}). Industry: {profile.industry}.\n"
              f"Business types to choose from for sub_type: {'; '.join(profile.sub_types)}.\n"
              f"Decision-maker titles we care about: {', '.join(profile.decision_titles)}.\n\n{body}")
    out: Extracted = llm.json(SYSTEM, prompt, Extracted)
    keep = []
    for f in out.facts:
        if f.source_url in pages and f.field in ALLOWED_FIELDS and f.value.strip() and f.quote.strip():
            keep.append(f.model_copy(update={"verified": False}))
    return keep, out


def apply_type(b: Business, out: Extracted, pages: dict[str, str], profile: Profile) -> None:
    """Set the shop type from its own site, or drop it if the site shows it is not this industry.
    Only when the quote is really on one of the fetched pages; otherwise keep the search-based type."""
    quote = out.sub_type_quote.strip()
    if not quote or not any(quote_supported(quote, text) for text in pages.values()):
        return
    choice = out.sub_type.strip().lower()
    match = next((st for st in profile.sub_types if st.lower() == choice), None)
    if match:
        b.sub_type = match
    elif choice == "none":
        b.status = "rejected"
        b.reject_reason = f'site shows it is not a {profile.industry} business: "{quote}"'


def estimate_workers(b: Business, ev: list[Evidence], job_ads: int, profile: Profile) -> tuple[int, str]:
    sites = max(b.num_sites, 1)
    if job_ads:
        per = max(job_ads, 2)
        return sites * per, f"{sites} sites × {per} techs (from {job_ads} open job ads)"
    team = next((e for e in ev if e.field == "team_size" and re.search(r"\d+", e.value)), None)
    if team:
        n = int(re.search(r"\d+", team.value).group())
        return n, f'site says "{team.quote}"'
    per = profile.default_techs_per_site.get(b.sub_type or "", 3)
    return sites * per, f"{sites} sites × {per} techs (sub-type default)"


def map_tasks(ev: list[Evidence], b: Business, profile: Profile) -> list[str]:
    """Pick the profile's tasks for this sub-type, most-mentioned services first."""
    tasks = list(profile.tasks.get(b.sub_type or "", []))
    services = [e.value for e in ev if e.field == "service"]
    if not tasks:
        return services[:3]
    if services:
        tasks.sort(key=lambda t: -max(fuzz.partial_ratio(t.lower(), s.lower()) for s in services))
    return tasks


def _job_ads(b: Business, settings, client, store, run: Run) -> int:
    if not settings.serper_api_key:
        return 0
    hits = cached_serper(f'site:naukri.com "{b.name}" technician', settings.serper_api_key, client, store,
                         run_id=run.id)
    first = b.name.split()[0].lower()
    return sum(1 for h in hits if first in (h["title"] + h["snippet"]).lower())


MAX_SUBPAGES = 3
# Pages most likely to name the owner or team come first; careers and store locators rarely do.
_PREFER = ("team", "founder", "leadership", "management", "about", "contact", "branch", "location", "store", "career")


def pick_subpages(links: list[str], limit: int = MAX_SUBPAGES) -> list[str]:
    def rank(url: str) -> int:
        path = url.lower().rsplit("/", 2)[-2:]
        return next((i for i, word in enumerate(_PREFER) if word in "/".join(path)), len(_PREFER))
    return sorted(links, key=rank)[:limit]


def _enrich_one(b: Business, run: Run, profile: Profile, store, settings, llm, client, offline: bool) -> None:
    ev: list[Evidence] = []
    if b.website:
        home = fetch_page(b.website, store, client, offline=offline, run_id=run.id)
        if len(home.strip()) < MIN_READABLE:
            b.status, b.reject_reason = "needs_review", "no readable website"
        else:
            subs = pick_subpages(cached_links(b.website, store))
            texts = run_parallel(lambda u: fetch_page(u, store, client, offline=offline, run_id=run.id), subs, len(subs))
            pages = {b.website: home, **{u: t for u, t in zip(subs, texts) if t.strip()}}
            ev, out = extract(b, pages, llm, profile)
            apply_type(b, out, pages, profile)
            for e in ev:
                store.add_evidence(b.id, e)
    job_ads = 0 if offline else _job_ads(b, settings, client, store, run)
    if job_ads:
        b.signals.append(f"{job_ads} technician job ads on Naukri")
    b.tasks = map_tasks(ev, b, profile)
    b.worker_estimate, b.worker_method = estimate_workers(b, ev, job_ads, profile)
    b.stage_done.append("enrich")
    store.upsert_business(b)


def enrich(run: Run, profile: Profile, store, settings, llm, client: httpx.Client, *, offline: bool = False,
           workers: int = 1, only: set[str] | None = None) -> None:
    todo = [b for b in store.businesses(run.id)
            if "enrich" not in b.stage_done and b.status != "rejected" and (only is None or b.id in only)]
    run_parallel(lambda b: _enrich_one(b, run, profile, store, settings, llm, client, offline), todo, workers)
