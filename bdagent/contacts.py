"""Stage 3: find the decision-maker and a backup for each business.

People come from three places: the business's own site (Task 6 evidence), MCA directors and
LinkedIn profiles found through Google. Nobody is made up: every person is an Evidence item with a
source page, and the verify stage decides how far to trust them.
"""
from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

from .db import new_id
from .discover import domain_of
from .models import Contact, Evidence, Run
from .parallel import run_parallel
from .profile import Profile
from .sources.email_finder import is_generic
from .sources.mca import mca_directors
from .sources.search import cached_serper
from .verify import normalise_text, quote_supported, value_in_quote

HONORIFICS = r"\b(mr|mrs|ms|dr|sh|shri|smt|ji|er|ca)\b\.?"


def norm_name(name: str) -> str:
    return normalise_text(name)


CITY_ALIASES = {"delhi": ["delhi", "gurugram", "gurgaon", "noida", "ghaziabad", "faridabad"],
                "hyderabad": ["hyderabad", "secunderabad", "telangana"], "bengaluru": ["bengaluru", "bangalore"],
                "mumbai": ["mumbai", "thane", "navi mumbai"]}


def _city_words(city: str) -> list[str]:
    first = city.split()[0].lower()
    return CITY_ALIASES.get(first, [first])


def _split(value: str) -> tuple[str, str]:
    name, _, title = value.partition("|")
    name = re.sub(HONORIFICS, " ", name, flags=re.I)
    name = " ".join(name.replace(".", " ").split())
    return name, title.strip()


def _seniority(title: str, titles: list[str]) -> int:
    t = title.lower()
    for i, want in enumerate(titles):
        if want.lower() in t:
            return i
    return len(titles)


ORG_WORDS = {"pvt", "private", "ltd", "limited", "llp", "inc", "international", "enterprises", "enterprise",
             "solutions", "services", "technologies", "technology", "systems", "industries", "healthcare", "group",
             "company", "co", "corporation", "traders", "agency", "india"}


def looks_like_org(name: str) -> bool:
    return any(w in ORG_WORDS for w in norm_name(name).split())


# Titles that are not decision-makers, unless the title also says they lead ("Chief Executive Officer").
JUNIOR_WORDS = {"deputy", "assistant", "associate", "executive", "engineer", "technician", "specialist", "intern",
                "trainee", "sales", "support", "staff", "analyst", "coordinator", "representative", "consultant",
                "developer", "designer", "accountant", "receptionist", "operator", "agent", "advisor", "mentor",
                "investor", "student", "volunteer", "freelancer"}
LEAD_WORDS = {"chief", "head", "founder", "cofounder", "owner", "proprietor", "director", "partner", "president",
              "ceo", "md", "chairman", "principal"}


def is_junior(title: str) -> bool:
    words = set(re.split(r"[^a-z]+", title.lower().replace("co-founder", "cofounder")))
    return bool(words & JUNIOR_WORDS) and not words & LEAD_WORDS


# Stock names that ship with website themes and UI kits; a "team" of these is template filler, not real people.
PLACEHOLDER_NAMES = {
    "john doe", "jane doe", "john smith", "jane smith", "daniel carter", "emily carter", "michael turner",
    "emma wilson", "sarah johnson", "david smith", "michael brown", "jessica brown", "robert fox", "jenny wilson",
    "esther howard", "cameron williamson", "brooklyn simmons", "leslie alexander", "jacob jones", "kristin watson",
    "savannah nguyen", "ralph edwards", "courtney henry", "theresa webb", "darlene robertson", "albert flores",
    "marvin mckinney", "guy hawkins", "floyd miles", "devon lane", "bessie cooper", "eleanor pena", "wade warren",
    "dianne russell", "kathryn murphy", "arlene mccoy", "jerome bell", "annette black", "ronald richards",
    "darrell steward", "cody fisher", "jane cooper",
}


# Words in a profile label that is not a person's name ("Teachers Ggn Sunil K Garg").
NON_NAME_WORDS = {"teacher", "teachers", "official", "store", "shop", "team", "admin", "careers", "jobs", "hr",
                  "ggn", "ncr", "hyd", "delhi", "gurgaon", "gurugram", "noida", "hyderabad", "mobile", "mobiles",
                  "repair", "service", "services", "support", "sales", "info", "contact"}


def not_a_name(name: str) -> bool:
    return any(w in NON_NAME_WORDS for w in norm_name(name).split())


def pick_contacts(people: list[Evidence], titles: list[str]) -> list[tuple[str, str, list[str]]]:
    """Group the people found by name and order them best first. Company names are not people; a one-word
    name ("Abdul") is kept but never placed above someone with a full name. Junior titles ("Deputy Manager")
    and website-template filler names ("Daniel Carter") are dropped."""
    groups: list[dict] = []
    for e in people:
        name, title = _split(e.value)
        if (not norm_name(name) or looks_like_org(name) or not_a_name(name) or is_junior(title)
                or norm_name(name) in PLACEHOLDER_NAMES):
            continue
        for g in groups:
            if fuzz.token_sort_ratio(norm_name(name), g["key"]) >= 90:
                break
        else:
            g = {"key": norm_name(name), "name": name, "title": title, "sources": []}
            groups.append(g)
        if _seniority(title, titles) < _seniority(g["title"], titles):
            g["title"] = title
        if e.source_url not in g["sources"]:
            g["sources"].append(e.source_url)
    groups.sort(key=lambda g: (len(g["key"].split()) < 2, _seniority(g["title"], titles), -len(g["sources"])))
    return [(g["name"], g["title"], g["sources"]) for g in groups]


def _role_org(parts: list[str], snippet: str) -> tuple[str, str]:
    """LinkedIn result titles come as "Name - Role - Org", "Name - Role, Org", "Name - Role at Org" or "Name - Org"."""
    if len(parts) >= 3:
        return parts[1], parts[2]
    rest = parts[1]
    for sep in (", ", " at "):
        if sep in rest:
            role, org = rest.split(sep, 1)
            return role.strip(), org.strip()
    m = re.match(r"\s*([^·]{2,60}?) at ([^·]+?)\s*·", snippet or "")
    if m and _same_org(rest, m.group(2)):
        return m.group(1).strip(), rest
    return "", rest


def _same_org(company: str, org: str) -> bool:
    n, o = normalise_text(company), normalise_text(org)
    if not n or not o:
        return False
    return o.startswith(n) or (n.startswith(o) and len(o) >= 0.6 * len(n)) or fuzz.ratio(n, o) >= 85


def linkedin_people(company: str, city: str, serper_key: str | None, client, store, *, website: str | None = None,
                    offline: bool = False, run_id: str | None = None) -> list[Evidence]:
    q = f'site:linkedin.com/in "{company}" (founder OR owner OR director OR operations)'
    out = []
    for h in cached_serper(q, serper_key, client, store, offline=offline, run_id=run_id):
        title, link = h["title"], h["link"]
        if "linkedin.com/in/" not in link:
            continue
        head = title.split(" | LinkedIn")[0]
        parts = [p.strip() for p in head.split(" - ")]
        if len(parts) < 2:
            continue
        role, org = _role_org(parts, h["snippet"])
        # The result must be about this company (its name, not just shared words) in this city or with its domain.
        if not _same_org(company, org):
            continue
        text = (title + " " + h["snippet"]).lower()
        stem = (domain_of(website) or "").split(".")[0] if website else ""
        # Without the city, the domain alone is enough only when the org is this exact company: "Respawn" the
        # printer shop is not "Respawn Entertainment" the game studio.
        # A title Google cut off ("... at Respawn ...") hides the rest of the company name, so it is not exact.
        cut = org.rstrip().endswith(("...", "…"))
        exact = not cut and fuzz.ratio(normalise_text(company), normalise_text(org)) >= 85
        if not any(w in text for w in _city_words(city)) and not (len(stem) > 3 and stem in text and exact):
            continue
        store.cache_page(link, title)  # the verifier checks the quote against this
        out.append(Evidence(field="person", value=f"{parts[0]} | {role}", source_url=link, quote=title))
    return out


def find_contacts(run: Run, profile: Profile, store, settings, client, *, offline: bool = False,
                  workers: int = 1, only: set[str] | None = None) -> None:
    todo = [b for b in store.businesses(run.id)
            if "contacts" not in b.stage_done and b.status != "rejected" and (only is None or b.id in only)]
    run_parallel(lambda b: _contacts_one(b, run, profile, store, settings, client, offline), todo, workers)


def _contacts_one(b, run: Run, profile: Profile, store, settings, client, offline: bool) -> None:
    ev = store.evidence(b.id)
    people = [e for e in ev if e.field == "person"]
    legal = next((e.value for e in ev if e.field == "legal_name" and value_in_quote(e.field, e.value, e.quote)
                  and quote_supported(e.quote, store.page(e.source_url) or "")), None)
    if legal:
        mca = mca_directors(legal, store, client, settings.serper_api_key, offline=offline, run_id=run.id)
        for e in mca:
            store.add_evidence(b.id, e)
        people += mca
    # A brand's dealer often carries the brand's name; searching LinkedIn for it finds the brand's head office.
    if (settings.serper_api_key or offline) and not b.brand_dealer:
        li = linkedin_people(b.name, b.city, settings.serper_api_key, client, store, website=b.website,
                             offline=offline, run_id=run.id)
        for e in li:
            store.add_evidence(b.id, e)
        people += li

    # Only addresses printed on the business's own pages count: the quote must be on the saved page. Never guessed.
    site_emails = [e.value.lower() for e in ev if e.field == "email" and value_in_quote(e.field, e.value, e.quote)
                   and quote_supported(e.quote, store.page(e.source_url) or "")]
    store.delete_contacts(b.id)
    for role, (name, title, sources) in zip(("primary", "backup"), pick_contacts(people, profile.decision_titles)):
        first = norm_name(name).split()[0] if norm_name(name) else ""
        personal = [m for m in site_emails if not is_generic(m) and first and first in m.split("@")[0]]
        email, status = None, "none"
        if personal:
            email, status = personal[0], "found"
        elif generic := [m for m in site_emails if is_generic(m)]:
            email, status = generic[0], "generic"
        store.upsert_contact(Contact(
            id=new_id(), business_id=b.id, role=role, name=name, title=title or None,
            linkedin_url=next((s for s in sources if "linkedin.com/in/" in s), None),
            email=email, email_status=status, phone=b.phone if role == "primary" else None,
            confidence="single_source", sources=sources))
    b.stage_done.append("contacts")
    store.upsert_business(b)
