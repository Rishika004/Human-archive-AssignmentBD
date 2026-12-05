import httpx
import respx

from bdagent.enrich import Extracted, enrich, estimate_workers, extract
from bdagent.models import Business, Evidence
from bdagent.profile import Profile
from bdagent.settings import Settings

LONG = "Fixit Mobile Repair. " + "We do chip level soldering and screen replacement for all phones. " * 5
HOME = f"<html><body><p>{LONG}</p><p>Founded by Ravi Kumar, Owner.</p><a href='/about'>About</a></body></html>"
ABOUT = "<html><body><p>Our team of 12 technicians works across 3 branches. Ravi Kumar, Founder.</p></body></html>"


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"mobile and laptop repair": 1.0},
                   queries=["q {locality}"], localities={"Hyderabad": ["Ameerpet"]},
                   tasks={"mobile and laptop repair": ["replacing phone screens", "micro-soldering boards"]},
                   decision_titles=["Owner"], angle="a", default_techs_per_site={"mobile and laptop repair": 5})


def biz(store, run, **kw):
    b = Business(id=kw.pop("id", "b1"), run_id=run.id, name="Fixit", city="Hyderabad",
                 sub_type="mobile and laptop repair", **kw)
    store.upsert_business(b)
    return b


def test_extract_discards_facts_from_unfetched_pages(fake_llm, store):
    run = store.create_run("r", "Hyderabad")
    b = biz(store, run, website="https://fixit.in/")
    llm = fake_llm({"Extracted": {"facts": [
        {"field": "person", "value": "Ravi Kumar | Owner", "source_url": "https://fixit.in/", "quote": "Ravi Kumar, Owner"},
        {"field": "person", "value": "Made Up | CEO", "source_url": "https://elsewhere.com/", "quote": "Made Up, CEO"},
    ]}})
    facts, _ = extract(b, {"https://fixit.in/": LONG}, llm, profile())
    assert [f.value for f in facts] == ["Ravi Kumar | Owner"]


def test_estimate_workers_default():
    b = Business(id="b", run_id="r", name="x", city="Hyderabad", sub_type="mobile and laptop repair", num_sites=3)
    assert estimate_workers(b, [], 0, profile()) == (15, "3 sites × 5 techs (sub-type default)")


def test_estimate_workers_from_team_size():
    b = Business(id="b", run_id="r", name="x", city="Hyderabad", sub_type="mobile and laptop repair", num_sites=3)
    ev = [Evidence(field="team_size", value="12", source_url="u", quote="team of 12 technicians")]
    n, method = estimate_workers(b, ev, 0, profile())
    assert n == 12 and "team of 12" in method


def test_estimate_workers_from_job_ads():
    b = Business(id="b", run_id="r", name="x", city="Hyderabad", sub_type="mobile and laptop repair", num_sites=2)
    n, method = estimate_workers(b, [], 4, profile())
    assert n == 8 and "job ads" in method


@respx.mock
def test_enrich_happy_path(fake_llm, store):
    run = store.create_run("r", "Hyderabad")
    biz(store, run, website="https://fixit.in/", num_sites=3)
    respx.get("https://fixit.in/").mock(return_value=httpx.Response(200, html=HOME))
    respx.get("https://fixit.in/about").mock(return_value=httpx.Response(200, html=ABOUT))
    llm = fake_llm({"Extracted": {"facts": [
        {"field": "service", "value": "screen replacement", "source_url": "https://fixit.in/", "quote": "screen replacement"},
        {"field": "team_size", "value": "12", "source_url": "https://fixit.in/about", "quote": "team of 12 technicians"},
    ]}})
    with httpx.Client() as c:
        enrich(run, profile(), store, Settings(_env_file=None), llm, c)
    b = store.businesses(run.id)[0]
    assert "enrich" in b.stage_done
    assert b.worker_estimate == 12
    assert b.tasks and b.tasks[0] == "replacing phone screens"
    assert {e.field for e in store.evidence("b1")} >= {"service", "team_size"}


@respx.mock
def test_unreadable_site_goes_to_review_without_llm(fake_llm, store):
    run = store.create_run("r", "Hyderabad")
    biz(store, run, website="https://js-only.in/")
    respx.get("https://js-only.in/").mock(return_value=httpx.Response(200, html="<html><body><div id=app></div></body></html>"))
    llm = fake_llm({})
    with httpx.Client() as c:
        enrich(run, profile(), store, Settings(_env_file=None), llm, c)
    b = store.businesses(run.id)[0]
    assert b.status == "needs_review" and b.reject_reason == "no readable website"
    assert llm.calls == []
    assert b.worker_estimate is not None


def test_no_website_kept_as_candidate(fake_llm, store):
    run = store.create_run("r", "Hyderabad")
    biz(store, run, website=None)
    llm = fake_llm({})
    with httpx.Client() as c:
        enrich(run, profile(), store, Settings(_env_file=None), llm, c)
    b = store.businesses(run.id)[0]
    assert b.status == "candidate" and "enrich" in b.stage_done and llm.calls == []


def test_already_enriched_is_skipped(fake_llm, store):
    run = store.create_run("r", "Hyderabad")
    biz(store, run, website="https://fixit.in/", stage_done=["discover", "enrich"])
    llm = fake_llm({})
    with httpx.Client() as c:  # no respx: any request would fail
        enrich(run, profile(), store, Settings(_env_file=None), llm, c)
    assert llm.calls == []
