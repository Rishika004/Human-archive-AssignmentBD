import httpx
import pytest
import respx

from bdagent.discover import dedupe, discover, domain_of, normalise_name, normalise_phone
from bdagent.profile import Profile
from bdagent.settings import Settings
from bdagent.sources.places import QuotaError, text_search

URL = "https://places.googleapis.com/v1/places:searchText"


def place(pid, name, website=None, phone=None, reviews=10, address="Ameerpet, Hyderabad"):
    d = {"id": pid, "displayName": {"text": name}, "formattedAddress": address,
         "userRatingCount": reviews, "rating": 4.5, "types": ["electronics_store"],
         "googleMapsUri": f"https://maps.google.com/?cid={pid}"}
    if website:
        d["websiteUri"] = website
    if phone:
        d["nationalPhoneNumber"] = phone
    return d


FIXTURE = [
    place("p1", "Yaantra", "https://www.yaantra.com/", "040 1111 2222"),
    place("p2", "Yaantra Mobile Repair Centre", "https://yaantra.com/stores/hyd", "040 3333 4444"),
    place("p3", "YAANTRA - Koti", "https://yaantra.com", None),
    place("p4", "Ravi Mobiles", None, None, reviews=3),
    place("p5", "Hyderabad Mobile Wholesale Hub", "https://wh.in", "040 5555 6666"),
]


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"mobile and laptop repair": 1.0},
                   queries=["mobile repair {locality}"], localities={"Hyderabad": ["Ameerpet"]},
                   tasks={}, decision_titles=["Owner"], negative_keywords=["wholesale"], angle="a")


def test_normalisers():
    assert normalise_phone("098480 12345") == "+919848012345"
    assert normalise_phone("+91 98480-12345") == "+919848012345"
    assert normalise_phone(None) is None
    assert domain_of("https://www.Yaantra.com/stores") == "yaantra.com"
    assert normalise_name("YAANTRA - Koti") == "yaantra koti"


def test_chain_variants_grouped_by_domain():
    groups = dedupe(FIXTURE[:4])
    sizes = sorted(len(g) for g in groups)
    assert sizes == [1, 3]


@respx.mock
def test_discover_writes_businesses(store):
    respx.post(URL).mock(return_value=httpx.Response(200, json={"places": FIXTURE}))
    run = store.create_run("Repair", "Hyderabad")
    s = Settings(_env_file=None, google_places_api_key="k")
    with httpx.Client() as c:
        out = discover(run, "Hyderabad", profile(), store, s, c, limit=50)
    by_name = {b.name: b for b in out}
    assert by_name["Yaantra"].num_sites == 3
    assert "Ravi Mobiles" in by_name and by_name["Ravi Mobiles"].website is None
    assert by_name["Ravi Mobiles"].maps_url
    assert not any("Wholesale" in n for n in by_name)
    assert len(store.businesses(run.id)) == len(out)
    assert store.get_run(run.id).counters["places_calls"] >= 1
    ev = store.evidence(by_name["Yaantra"].id)
    assert ev[0].field == "listing" and ev[0].quote == "Yaantra"


@respx.mock
def test_quota_error():
    respx.post(URL).mock(return_value=httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}}))
    with httpx.Client() as c, pytest.raises(QuotaError):
        text_search("mobile repair Ameerpet", "k", c)
