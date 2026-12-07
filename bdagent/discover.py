"""Discover candidate businesses from Google Places, merging chain branches into one business."""
from __future__ import annotations

import re
from itertools import product
from urllib.parse import urlparse

import httpx
from rapidfuzz import fuzz

from bdagent.db import Store, new_id
from bdagent.models import Business, Evidence, Run
from bdagent.profile import Profile
from bdagent.settings import Settings
from bdagent.sources.places import text_search

# Hosts many unrelated businesses share; never merge on these.
SHARED_HOSTS = {
    "business.site", "facebook.com", "instagram.com", "linktr.ee", "wa.me", "justdial.com",
    "google.com", "sites.google.com", "indiamart.com", "sulekha.com", "youtube.com", "blogspot.com",
    "wixsite.com", "godaddysites.com", "x.com", "twitter.com", "linkedin.com",
}


# Brand sites that franchised / authorised service centres link to: not one business.
BRAND_HOSTS = {
    "samsung.com", "apple.com", "mi.com", "lg.com", "sony.co.in", "oneplus.in", "vivo.com", "oppo.com", "realme.com",
    "hp.com", "dell.com", "lenovo.com", "asus.com", "acer.com", "whirlpoolindia.com", "godrej.com", "voltas.com",
    "daikinindia.com", "bluestarindia.com", "heromotocorp.com", "honda2wheelersindia.com", "tvsmotor.com",
    "bajajauto.com", "royalenfield.com", "kent.co.in", "aquaguard.com", "titan.co.in", "bata.in",
    "herocycles.com", "okinawascooters.com", "firefoxlife.com", "avoncycles.com", "heroelectric.in", "olaelectric.com",
    "atherenergy.com", "suzukimotorcycle.co.in", "yamaha-motor-india.com", "epson.co.in", "epson.com", "canon.co.in",
    "nikon.co.in", "brother.in", "ricoh.co.in", "xerox.com", "kyoceradocumentsolutions.co.in", "philips.co.in",
    "panasonic.com", "haier.com", "ifbappliances.com", "casio.com", "fossil.com",
}

# Store-locator pages a brand runs for its dealers ("dealers.okinawascooters.com/...").
LOCATOR_HOST_PREFIXES = ("dealers.", "dealer.", "stores.", "store.", "locator.", "storelocator.")
LOCATOR_PATHS = ("/stores/", "/store/", "/dealers/", "/dealer/", "/store-locator", "/storelocator", "/service-center")


def _site_stem(domain: str) -> str:
    """The name part of a domain: "stores.firefoxlife.com" -> "firefoxlife", "epson.co.in" -> "epson"."""
    parts = [p for p in domain.split(".") if p not in {"www", "com", "co", "in", "net", "org", "app", "site"}]
    return parts[-1] if parts else ""


def brand_page(name: str, url: str | None) -> bool:
    """True when the listing's website is a brand's page (its own site or a dealer locator), not the shop's.
    A dealer given the brand's site would get the brand's executives as its contacts."""
    dom = domain_of(url)
    if not dom:
        return False
    if any(dom == h or dom.endswith("." + h) for h in BRAND_HOSTS) or dom.startswith(LOCATOR_HOST_PREFIXES):
        return True
    stem, flat = _site_stem(dom), normalise_name(name).replace(" ", "")
    own = bool(stem) and (stem in flat or flat in stem)
    if not own and any(p in urlparse(url).path.lower() for p in LOCATOR_PATHS):
        return True
    m = re.search(r"\bauthori[sz]ed\b", name, re.I)  # "Hero Cycles Authorised Dealer - RK Cycle Traders"
    if m:
        brand = normalise_name(name[:m.start()]).replace(" ", "")
        return bool(brand and stem) and (stem in brand or brand in stem)
    return False


def normalise_phone(p: str | None) -> str | None:
    if not p:
        return None
    digits = re.sub(r"\D", "", p)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    digits = digits.lstrip("0")
    return "+91" + digits if len(digits) >= 10 else None


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url if "//" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.") or None


def normalise_name(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", name.lower())).strip()


def _shared(domain: str | None) -> bool:
    return not domain or any(domain == h or domain.endswith("." + h) for h in SHARED_HOSTS | BRAND_HOSTS)


def dedupe(places: list[dict]) -> list[list[dict]]:
    """Group places that are the same business or branches of one chain (union-find)."""
    parent = list(range(len(places)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        parent[find(i)] = find(j)

    keys: dict[tuple[str, str], int] = {}
    for i, p in enumerate(places):
        dom = domain_of(p.get("websiteUri"))
        for key in (
            ("id", p.get("id")),
            ("phone", normalise_phone(p.get("nationalPhoneNumber"))),
            ("domain", None if _shared(dom) else dom),
        ):
            if key[1]:
                if key in keys:
                    union(i, keys[key])
                else:
                    keys[key] = i
    names = [normalise_name(p.get("displayName", {}).get("text", "")) for p in places]
    phones = [normalise_phone(p.get("nationalPhoneNumber")) for p in places]
    for i in range(len(places)):
        for j in range(i + 1, len(places)):
            a, b = names[i], names[j]
            if not (a and b and a.split()[0] == b.split()[0] and fuzz.token_sort_ratio(a, b) >= 92):
                continue
            if phones[i] and phones[j] and phones[i] != phones[j]:
                continue  # same name, different phones, no shared own domain: separate businesses
            union(i, j)
    groups: dict[int, list[dict]] = {}
    for i, p in enumerate(places):
        groups.setdefault(find(i), []).append(p)
    return list(groups.values())


# Words in type names that say nothing about which type it is ("Digital Camera Service" is not a two-wheeler shop).
GENERIC_TYPE_WORDS = {"repair", "repairs", "service", "services", "servicing", "centre", "center", "shop", "store",
                      "equipment", "office", "and"}


def _sub_type(text: str, profile: Profile) -> str | None:
    """The type whose distinctive words appear most often in `text`; ties go to the earlier type."""
    t = text.lower()
    best, best_score = None, 0
    for st in profile.sub_types:
        words = [w for w in re.split(r"[\s/-]+", st.lower()) if len(w) > 3 and w not in GENERIC_TYPE_WORDS]
        score = sum(1 for w in words if w[:5] in t)
        score += sum(1 for w in profile.type_words.get(st, []) if re.search(r"\b" + re.escape(w.lower()), t))
        if score > best_score:
            best, best_score = st, score
    return best


def type_of(name: str, types: list[str], query: str, profile: Profile) -> str | None:
    """The business's own name and Google categories decide; the search phrase that found it is only a fallback
    (a laptop clinic found by a "bike service" search is still a laptop clinic)."""
    return _sub_type(" ".join([name, " ".join(types)]), profile) or _sub_type(query, profile)


def _is_place_name(name: str, city: str, profile: Profile) -> bool:
    """Listings named only after a place ("Koti,Hyderabad") are not a business we can name or contact."""
    place_words = set(normalise_name(city).split()) | {"india", "telangana", "delhi", "ncr", "new"}
    for loc in profile.localities.get(city, []):
        place_words |= set(normalise_name(loc).split())
    words = normalise_name(name).split()
    return bool(words) and all(w in place_words for w in words)


def _is_negative(name: str, profile: Profile) -> bool:
    n = name.lower()
    return any(k.lower() in n for k in profile.negative_keywords)


def discover(run: Run, city: str, profile: Profile, store: Store, settings: Settings,
             client: httpx.Client, limit: int, *, search=text_search) -> list[Business]:
    queries = profile.queries
    localities = profile.localities.get(city) or [city]
    raw: list[dict] = []
    seen_ids: set[str] = set()
    query_of: dict[str, str] = {}
    pairs = list(product(range(len(localities)), range(len(queries))))
    # interleave so early calls cover many sub-types and localities
    pairs.sort(key=lambda lq: (lq[1] + lq[0]) % max(len(queries), 1))
    for li, qi in pairs:
        q = queries[qi].format(locality=localities[li])
        results = search(q, settings.google_places_api_key, client)
        store.bump_counter(run.id, "places_calls")
        for p in results:
            if p["id"] not in seen_ids:
                seen_ids.add(p["id"])
                raw.append(p)
                query_of[p["id"]] = q
        if len(dedupe(raw)) >= limit:
            break
    out: list[Business] = []
    for group in dedupe(raw):
        group.sort(key=lambda p: -(p.get("userRatingCount") or 0))
        head = group[0]
        name = head.get("displayName", {}).get("text", "").strip()
        if not name or _is_negative(name, profile) or _is_place_name(name, city, profile):
            continue
        website = next((p["websiteUri"] for p in group if p.get("websiteUri") and not _shared(domain_of(p["websiteUri"]))
                        and not brand_page(name, p["websiteUri"])), None)
        b = Business(
            id=new_id(), run_id=run.id, name=name, place_id=head["id"], website=website,
            maps_url=head.get("googleMapsUri"), phone=normalise_phone(head.get("nationalPhoneNumber")),
            address=head.get("formattedAddress"), city=city, sub_type=type_of(name, head.get("types", []), query_of.get(head["id"], ""), profile),
            num_sites=len(group), rating=head.get("rating"),
            brand_dealer=any(brand_page(name, p.get("websiteUri")) for p in group),
            review_count=sum(p.get("userRatingCount") or 0 for p in group), stage_done=["discover"],
        )
        store.upsert_business(b)
        store.add_evidence(b.id, Evidence(field="listing", value=name, source_url=b.maps_url or "", quote=name, verified=True))
        out.append(b)
    return out
