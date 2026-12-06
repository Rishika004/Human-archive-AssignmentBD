"""Tests for the final-review findings (each failed before its fix)."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from bdagent.contacts import find_contacts, linkedin_people
from bdagent.discover import dedupe
from bdagent.models import Business, Contact, Evidence, Message
from bdagent.profile import Profile
from bdagent.settings import Config, Settings
from bdagent.verify import _same_person, normalise_text, verify

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
SITE = "https://fixit.in/"


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"mobile and laptop repair": 1.0},
                   queries=["q {locality}"], localities={"Hyderabad": ["Ameerpet"]},
                   tasks={"mobile and laptop repair": ["replacing screens"]}, decision_titles=["Founder", "Owner"],
                   angle="a", default_techs_per_site={"mobile and laptop repair": 4})


# --- Critical 1: people pinned to the wrong business ---------------------------------
@respx.mock
def test_linkedin_needs_city_or_domain_and_strong_name_match(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Asha Rao - Founder - Fix It Solutions | LinkedIn", "link": "https://in.linkedin.com/in/asha",
         "snippet": "Pune, Maharashtra"},
        {"title": "Ravi Kumar - Owner - Fix It | LinkedIn", "link": "https://in.linkedin.com/in/ravi",
         "snippet": "Hyderabad, Telangana"},
    ]}))
    with httpx.Client() as c:
        people = linkedin_people("Fix It", "Hyderabad", "k", c, store, website=SITE)
    assert [p.value for p in people] == ["Ravi Kumar | Owner"]


@respx.mock
def test_mca_uses_only_verified_legal_name_and_matching_zauba_page(store):
    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad", website=SITE,
                                   stage_done=["discover", "enrich"]))
    store.cache_page(SITE, "Fixit Mobile Repair Hyderabad")
    # legal name the LLM claimed but the page does not say
    store.add_evidence("b1", Evidence(field="legal_name", value="Fixit Pvt Ltd", source_url=SITE, quote="Fixit Pvt Ltd"))
    route = respx.get(url__regex=r"https://www\.zaubacorp\.com/.*").mock(return_value=httpx.Response(200, html="x"))
    respx.get("https://dns.google/resolve").mock(return_value=httpx.Response(200, json={"Status": 0}))
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None), c)
    assert not route.called


def test_zauba_page_must_name_the_company(store):
    from bdagent.sources.mca import directors_if_match

    text = "BIG OTHER COMPANY PRIVATE LIMITED\n01234567 RAJESH KUMAR Director 12 March 2015"
    assert directors_if_match("Fixit Mobile Private Limited", text, "https://www.zaubacorp.com/company/X") == []


# --- Critical 2: evidence value must be in its quote -----------------------------------
def test_value_not_in_quote_is_not_verified(store):
    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad", place_id="p",
                                   website=SITE, stage_done=["discover", "enrich", "contacts"]))
    store.cache_page(SITE, "Mail us at info@fixit.in. Our 5 technicians. Ravi Kumar, Owner.")
    for f, v, q in [("email", "ravi@fixit.in", "Mail us at info@fixit.in"),
                    ("team_size", "50", "Our 5 technicians"),
                    ("email", "info@fixit.in", "Mail us at info@fixit.in")]:
        store.add_evidence("b1", Evidence(field=f, value=v, source_url=SITE, quote=q))
    verify(run, store, Settings(_env_file=None), None, offline=True)
    ok = {(e.field, e.value): e.verified for e in store.evidence("b1")}
    assert ok[("email", "ravi@fixit.in")] is False
    assert ok[("team_size", "50")] is False
    assert ok[("email", "info@fixit.in")] is True


# --- Important 7: sheet numbers only from verified evidence -----------------------------
def test_worker_estimate_recomputed_from_verified_only(store):
    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad", place_id="p", num_sites=2,
                                   sub_type="mobile and laptop repair", worker_estimate=50,
                                   worker_method='site says "team of 50"', stage_done=["discover", "enrich", "contacts"]))
    store.cache_page(SITE, "Small shop.")
    store.add_evidence("b1", Evidence(field="team_size", value="50", source_url=SITE, quote="team of 50"))
    verify(run, store, Settings(_env_file=None), None, offline=True, profile=profile())
    b = store.business("b1")
    assert b.worker_estimate == 8 and "default" in b.worker_method


# --- Important 8: Indic scripts -------------------------------------------------------
def test_devanagari_names_keep_vowel_signs_and_drop_native_honorifics():
    assert normalise_text("श्री रमेश कुमार जी") == "रमेश कुमार"
    assert _same_person("श्री रमेश कुमार जी", "रमेश कुमार")
    assert normalise_text("శ్రీ రమేష్ గారు") == "రమేష్"


# --- Important 10: brand domains don't merge franchisees --------------------------------
def test_brand_domain_does_not_merge_franchisees():
    places = [
        {"id": "1", "displayName": {"text": "Samsung Service Centre"}, "websiteUri": "https://www.samsung.com/in/support/a",
         "nationalPhoneNumber": "040 1111 1111"},
        {"id": "2", "displayName": {"text": "Samsung Service Centre"}, "websiteUri": "https://www.samsung.com/in/support/b",
         "nationalPhoneNumber": "040 2222 2222"},
    ]
    assert len(dedupe(places)) == 2


# --- Important 3: mixed safe/live sequences --------------------------------------------
def test_live_followup_never_continues_a_safe_mode_sequence(store, settings_with_tests):
    from bdagent.send import send_due

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b", run_id=run.id, name="F", city="Hyderabad", rank=1))
    store.upsert_contact(Contact(id="c", business_id="b", role="primary", name="R", email="r@f.in", email_status="found"))
    store.add_message(Message(id="e0", contact_id="c", business_id="b", channel="email", step=0, body="x",
                              approved=True, sent_at=NOW, live=False, thread_id="t"))
    store.add_message(Message(id="e3", contact_id="c", business_id="b", channel="email", step=3, body="y", approved=True))

    class Em:
        sent = []

        def send(self, *a):
            self.sent.append(a)
            return "m", "t"
    em = Em()
    send_due(run, store, settings_with_tests, Config(), live=True, now=NOW + timedelta(days=4),
             senders={"email": em}, sleep=lambda s: None)
    assert em.sent == []
    assert any(e.type == "mode_mismatch" for e in store.events("b"))


def test_followup_refuses_simulate_days_with_live(store, settings_with_tests):
    from bdagent.followup import run_followup
    from bdagent.safety import LiveSendRefused

    store.create_run("r", "Hyderabad")
    with pytest.raises(LiveSendRefused):
        run_followup(store, settings_with_tests, Config(), live=True, simulate_days=3, senders={})


# --- Important 4: CallFlow always TEST_PHONE, suppression, poll errors -------------------
@respx.mock
def test_callflow_live_still_dials_test_phone_and_respects_suppression(store, settings_with_tests):
    import json
    from bdagent.extras.callflow import push_lead

    s = settings_with_tests.model_copy(update={"callflow_api_key": "ck", "callflow_campaign_id": "cmp",
                                               "callflow_base_url": "https://cf.test"})
    run = store.create_run("r", "Hyderabad")
    b = Business(id="b", run_id=run.id, name="F", city="Hyderabad", phone="+919000000000")
    route = respx.post("https://cf.test/v1/campaigns/cmp/leads").mock(return_value=httpx.Response(202, json={"leadId": "L"}))
    with httpx.Client() as c:
        push_lead(b, None, s, c, store=store, live=True)
        assert json.loads(route.calls.last.request.content)["lead"]["phone"] == "+919999999999"
        store.suppress("+919000000000", "optout")
        assert push_lead(b, None, s, c, store=store, live=False) is None


@respx.mock
def test_callflow_poll_error_does_not_abort_followup(store, settings_with_tests):
    from bdagent.followup import run_followup

    s = settings_with_tests.model_copy(update={"callflow_api_key": "ck", "callflow_campaign_id": "cmp",
                                               "callflow_base_url": "https://cf.test"})
    run = store.create_run("r", "Hyderabad")
    store.set_counter(run.id, "handoff", "callflow")
    store.upsert_business(Business(id="b", run_id=run.id, name="F", city="Hyderabad", rank=1))
    store.add_message(Message(id="cf", contact_id=None, business_id="b", channel="callflow_call", step=2, body="c",
                              approved=True, sent_at=NOW, external_id="L"))
    respx.get("https://cf.test/v1/leads/L/result").mock(return_value=httpx.Response(403, json={"error": "x"}))
    with httpx.Client() as c:
        out = run_followup(store, s, Config(), live=False, now=NOW, client=c, senders={}, sleep=lambda s: None)
    assert "stopped" in out


# --- Important 5: quota/network handling ----------------------------------------------
@respx.mock
def test_failed_fetch_is_not_cached(store):
    from bdagent.sources.web import fetch_page

    respx.get("https://down.in/").mock(side_effect=httpx.ConnectTimeout("t"))
    with httpx.Client() as c:
        assert fetch_page("https://down.in/", store, c) == ""
    assert store.page("https://down.in/") is None


@respx.mock
def test_serper_quota_raises(store, monkeypatch):
    from bdagent.sources import search
    from bdagent.sources.places import QuotaError
    from bdagent.sources.search import cached_serper

    monkeypatch.setattr(search, "_sleep", lambda s: None)
    route = respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(429, json={}))
    with httpx.Client() as c, pytest.raises(QuotaError):
        cached_serper("q", "k", c, store)
    assert route.call_count == 1 + len(search.RATE_LIMIT_WAITS)  # retried before giving up


@respx.mock
def test_serper_rate_limit_is_retried_not_treated_as_out_of_credits(store, monkeypatch):
    from bdagent.sources import search

    waits = []
    monkeypatch.setattr(search, "_sleep", waits.append)
    respx.post("https://google.serper.dev/search").mock(side_effect=[
        httpx.Response(429, json={"message": "Too many requests"}),
        httpx.Response(200, json={"organic": [{"title": "T", "link": "https://x.in", "snippet": "s"}]})])
    with httpx.Client() as c:
        assert search.cached_serper("q2", "k", c, store) == [{"title": "T", "link": "https://x.in", "snippet": "s"}]
    assert waits and waits[0] >= 1


def test_serper_calls_are_spaced_to_stay_under_five_a_second():
    from bdagent.sources.search import Pacer

    now, slept = [0.0], []
    pacer = Pacer(per_second=4, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    for _ in range(5):
        pacer.wait()
    assert now[0] >= 1.0 - 1e-9  # 5 calls at 4 a second take at least a second


def test_validation_and_gemini_errors_are_recoverable():
    import pydantic
    from bdagent.pipeline import RECOVERABLE

    assert issubclass(pydantic.ValidationError, RECOVERABLE)
    from google.genai import errors
    assert issubclass(errors.APIError, RECOVERABLE)


# --- Important 9: runs know about each other --------------------------------------------
def test_new_run_skips_business_contacted_in_earlier_run(store, settings_with_tests):
    from bdagent.send import send_due

    old = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="o", run_id=old.id, name="F", city="Hyderabad", place_id="P1", rank=1))
    store.add_message(Message(id="oe", contact_id=None, business_id="o", channel="email", step=0, body="x",
                              approved=True, sent_at=NOW - timedelta(days=5)))
    new = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="n", run_id=new.id, name="F", city="Hyderabad", place_id="P1", rank=1))
    store.upsert_contact(Contact(id="c", business_id="n", role="primary", name="R", email="r@f.in", email_status="found"))
    store.add_message(Message(id="ne", contact_id="c", business_id="n", channel="email", step=0, body="x", approved=True))

    class Em:
        sent = []

        def send(self, *a):
            self.sent.append(a)
            return "m", "t"
    em = Em()
    send_due(new, store, settings_with_tests, Config(), live=False, now=NOW, senders={"email": em}, sleep=lambda s: None)
    assert em.sent == [] and any(e.type == "already_contacted" for e in store.events("n"))


def test_followup_processes_every_active_run(store, settings_with_tests):
    from bdagent.followup import run_followup

    a = store.create_run("A", "Hyderabad")
    store.upsert_business(Business(id="a1", run_id=a.id, name="A", city="Hyderabad", rank=1))
    store.upsert_contact(Contact(id="ca", business_id="a1", role="primary", name="R", email="r@a.in", email_status="found"))
    store.add_message(Message(id="a0", contact_id="ca", business_id="a1", channel="email", step=0, body="x",
                              approved=True))
    store.create_run("B", "Hyderabad")  # newer run with nothing to send

    class Em:
        sent = []

        def send(self, *a):
            self.sent.append(a)
            return "m", "t"
    em = Em()
    run_followup(store, settings_with_tests, Config(), live=False, now=NOW, senders={"email": em}, sleep=lambda s: None)
    assert len(em.sent) == 1


def test_not_interested_call_suppresses(store):
    from bdagent.extras.callflow import handle_result

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b", run_id=run.id, name="F", city="Hyderabad", phone="+919000000000"))
    handle_result("b", {"disposition": "completed", "analysis": {"evaluation": {"interested": False}, "extraction": {}}},
                  store)
    assert store.is_suppressed("+919000000000")


# --- Important 6: CSV before drafting --------------------------------------------------
def test_csv_written_even_if_drafting_fails(tmp_path, fake_llm, monkeypatch):
    import bdagent.pipeline as pl
    from bdagent.llm import LLMRefused
    from bdagent.profile import save_profile

    save_profile(profile(), str(tmp_path / "profiles"))
    monkeypatch.setattr(pl, "draft_all", lambda *a, **k: (_ for _ in ()).throw(LLMRefused("no")))
    settings = Settings(_env_file=None, google_places_api_key="k", db_path=str(tmp_path / "t.db"))
    with pytest.raises(pl.StageError):
        pl.run_pipeline("Repair", "Hyderabad", 50, settings, Config(), profiles_dir=str(tmp_path / "profiles"),
                        out_dir=str(tmp_path / "out"), llm=fake_llm({}), search=lambda *a: [],
                        echo=lambda *a, **k: None)
    assert list((tmp_path / "out").glob("*/top_50.csv"))


# --- Live test run findings (2026-12-05) ------------------------------------------------
@respx.mock
def test_linkedin_org_must_match_business_name_not_just_contain_its_words(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Saidulu Peruvala - District hospital king koti hyderabad", "link": "https://in.linkedin.com/in/s",
         "snippet": "Private at District hospital king koti hyderabad"},
    ]}))
    with httpx.Client() as c:
        assert linkedin_people("Koti,Hyderabad", "Hyderabad", "k", c, store) == []


@respx.mock
def test_linkedin_comma_title_format_parsed(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "SHRAVAN KUMAR - Owner, SRI SAI MOBILES", "link": "https://in.linkedin.com/in/sk",
         "snippet": "Owner, SRI SAI MOBILES · Location: Hyderabad."},
        {"title": "Praveen Kovuri - Sri Balaji mobiles and Electronics", "link": "https://in.linkedin.com/in/pk",
         "snippet": "Business Owner at Sri Balaji mobiles and Electronics · Location: Hyderabad."},
    ]}))
    with httpx.Client() as c:
        a = linkedin_people("Sri Sai Mobiles", "Hyderabad", "k", c, store)
        b = linkedin_people("Sri Balaji Mobiles", "Hyderabad", "k", c, store)
    assert [p.value for p in a] == ["SHRAVAN KUMAR | Owner"]
    assert [p.value for p in b] == ["Praveen Kovuri | Business Owner"]


def test_place_named_only_after_a_locality_is_dropped(store):
    from bdagent.discover import discover

    run = store.create_run("r", "Hyderabad")
    places = [{"id": "x", "displayName": {"text": "Koti,Hyderabad"}, "googleMapsUri": "m1", "types": []},
              {"id": "y", "displayName": {"text": "Fixit Mobile Repair"}, "googleMapsUri": "m2", "types": []}]
    p = profile().model_copy(update={"localities": {"Hyderabad": ["Koti, Hyderabad"]}})
    out = discover(run, "Hyderabad", p, store, Settings(_env_file=None), None, 10, search=lambda *a: places)
    assert [b.name for b in out] == ["Fixit Mobile Repair"]
