"""Speed changes: parallel stages, low thinking, fewer pages, one LLM call per final row, early stop."""
import threading
import time

import httpx
import respx

from bdagent.models import Business, Contact
from bdagent.profile import Profile
from bdagent.settings import Config, Settings

LONG = "Fixit repairs phones and laptops in Hyderabad every day. " * 10


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"m": 1.0}, queries=["q {locality}"],
                   localities={"Hyderabad": ["Ameerpet"]}, tasks={"m": ["replacing screens"]},
                   decision_titles=["Owner"], angle="Paid hours.", default_techs_per_site={"m": 4})


def test_store_is_safe_across_threads(store):
    run = store.create_run("r", "Hyderabad")

    def work(t):
        for i in range(30):
            store.upsert_business(Business(id=f"{t}-{i}", run_id=run.id, name="F", city="Hyderabad"))
            store.bump_counter(run.id, "n")

    threads = [threading.Thread(target=work, args=(t,)) for t in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(store.businesses(run.id)) == 240
    assert store.get_run(run.id).counters["n"] == 240


def test_throttled_spaces_calls_from_many_threads():
    from bdagent.llm import Throttled

    class Inner:
        usage = {}

        def text(self, s, p):
            return "ok"

    t = Throttled(Inner(), rpm=600)  # one call every 0.1 s
    t0 = time.monotonic()
    threads = [threading.Thread(target=t.text, args=("s", "p")) for _ in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert time.monotonic() - t0 >= 0.38


def test_gemini_asks_for_low_thinking():
    from google.genai import types

    from bdagent.llm import GeminiLLM

    seen = []

    class Models:
        def generate_content(self, **kw):
            seen.append(kw["config"])
            return type("R", (), {"text": "x", "parsed": None, "usage_metadata": None})()

    llm = GeminiLLM.__new__(GeminiLLM)
    llm.client = type("C", (), {"models": Models()})()
    llm.model, llm.usage, llm.sleep = "m", {"input_tokens": 0, "output_tokens": 0}, lambda s: None
    llm.text("s", "p")
    assert seen[0].thinking_config.thinking_level == types.ThinkingLevel.LOW


def _site_business(store, run, i):
    url = f"https://shop{i}.in/"
    store.cache_page(url, LONG)
    store.cache_page("links:" + url, "[]")
    store.upsert_business(Business(id=f"b{i}", run_id=run.id, name=f"Shop {i}", city="Hyderabad", website=url,
                                   sub_type="m", place_id=f"p{i}"))


def test_enrich_works_on_several_businesses_at_once(store):
    from bdagent.enrich import enrich

    run = store.create_run("r", "Hyderabad")
    for i in range(8):
        _site_business(store, run, i)

    class SlowLLM:
        usage = {}

        def json(self, system, prompt, schema):
            time.sleep(0.25)
            return schema(facts=[])

    t0 = time.monotonic()
    enrich(run, profile(), store, Settings(_env_file=None), SlowLLM(), None, offline=True, workers=8)
    assert time.monotonic() - t0 < 1.0  # one at a time would take 2 s
    assert all("enrich" in b.stage_done for b in store.businesses(run.id))


def test_enrich_reads_home_plus_three_most_useful_subpages(store, fake_llm):
    import json

    from bdagent.enrich import enrich

    run = store.create_run("r", "Hyderabad")
    home = "https://shop.in/"
    subs = [home + p for p in ("careers", "store-locator", "contact", "branches", "about-us", "our-team")]
    store.cache_page(home, LONG)
    store.cache_page("links:" + home, json.dumps(subs))
    for u in subs:
        store.cache_page(u, LONG)
    store.upsert_business(Business(id="b", run_id=run.id, name="Shop", city="Hyderabad", website=home, sub_type="m"))
    llm = fake_llm({"Extracted": {"facts": []}})
    enrich(run, profile(), store, Settings(_env_file=None), llm, None, offline=True)
    prompt = llm.calls[0][1]
    pages = [line.split("=== PAGE ")[1].split(" ===")[0] for line in prompt.splitlines() if "=== PAGE " in line]
    assert pages == [home, home + "our-team", home + "about-us", home + "contact"]


def test_enrich_restricted_to_given_ids(store):
    from bdagent.enrich import enrich

    run = store.create_run("r", "Hyderabad")
    for i in range(3):
        _site_business(store, run, i)

    class LLM:
        usage = {}

        def json(self, system, prompt, schema):
            return schema(facts=[])

    enrich(run, profile(), store, Settings(_env_file=None), LLM(), None, offline=True, only={"b1"})
    done = {b.id for b in store.businesses(run.id) if "enrich" in b.stage_done}
    assert done == {"b1"}


def test_rank_makes_no_llm_call_and_gives_a_plain_reason(store):
    from bdagent.rank import rank

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="a", run_id=run.id, name="A", city="Hyderabad", status="verified", num_sites=3,
                                   review_count=120, sub_type="m"))
    store.upsert_contact(Contact(id="c", business_id="a", role="primary", name="Ravi Kumar", title="Owner",
                                 confidence="verified"))

    class NoLLM:
        def text(self, *a):
            raise AssertionError("rank must not call the LLM")

        json = text

    out = rank(run, profile(), store, NoLLM(), target=5)
    assert out[0].why and "3 sites" in out[0].why


def test_draft_writes_the_why_text_in_the_same_call(store, fake_llm):
    from bdagent.draft import draft_all

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="a", run_id=run.id, name="A", city="Hyderabad", status="verified", rank=1,
                                   why="3 sites", worker_estimate=4, worker_method="1 sites × 4 techs (sub-type default)"))
    store.upsert_contact(Contact(id="c", business_id="a", role="primary", name="Ravi Kumar", title="Owner",
                                 confidence="verified"))
    drafts = {"email_subject": "s", "email_body": "b", "email_bump": "x", "email_final": "y", "linkedin_note": "n",
              "linkedin_dm": "d", "whatsapp_text": "w", "why": "Likely a busy shop with three sites."}
    llm = fake_llm({"Drafts": drafts})
    draft_all(run, profile(), store, Settings(_env_file=None), llm)
    assert store.business("a").why == "Likely a busy shop with three sites."
    assert len(llm.calls) == 1
    prompt = llm.calls[0][1].lower()
    assert "estimate" in prompt and "typical" in prompt


PAGE = ("<html><body><p>" + "Fixit Mobile Repair in Hyderabad does chip level soldering and screen work. " * 5
        + "</p><p>Ravi Kumar, Owner.</p></body></html>")


def _llm():
    from tests.conftest import FakeLLM

    def extracted(prompt):
        url = prompt.split("=== PAGE ")[1].split(" ===")[0]
        return {"facts": [{"field": "person", "value": "Ravi Kumar | Owner", "source_url": url,
                           "quote": "Ravi Kumar, Owner"}]}
    drafts = {"email_subject": "Paid filming", "email_body": "Hi Ravi.", "email_bump": "Nudge.", "email_final": "Last.",
              "linkedin_note": "Hi", "linkedin_dm": "Hi", "whatsapp_text": "Namaste", "why": "Busy shop."}
    return FakeLLM({"Extracted": extracted, "Drafts": drafts})


@respx.mock
def test_pipeline_stops_checking_once_enough_rows_are_verified(tmp_path):
    from bdagent.pipeline import run_pipeline
    from bdagent.profile import save_profile

    p = Profile(industry="Gadget Repair", slug="gadget-repair", sub_types={"mobile and laptop repair": 1.0},
                queries=["mobile repair {locality}"], localities={"Hyderabad": ["Ameerpet"]},
                tasks={"mobile and laptop repair": ["replacing phone screens"]}, decision_titles=["Owner"], angle="a",
                default_techs_per_site={"mobile and laptop repair": 4})
    save_profile(p, str(tmp_path / "profiles"))
    places = [{"id": f"p{i}", "displayName": {"text": f"Fixit {i} Mobile Repair"},
               "websiteUri": f"https://fixit{i}.in/", "googleMapsUri": f"https://maps.google.com/?cid={i}",
               "userRatingCount": 10 * i, "nationalPhoneNumber": f"0900000{i:04d}", "types": ["electronics_store"]}
              for i in range(1, 13)]
    for i in range(1, 13):
        respx.get(f"https://fixit{i}.in/").mock(return_value=httpx.Response(200, html=PAGE))
    respx.get("https://dns.google/resolve").mock(return_value=httpx.Response(200, json={"Status": 0}))
    settings = Settings(_env_file=None, google_places_api_key="k", db_path=str(tmp_path / "t.db"))
    llm = _llm()
    run = run_pipeline("Gadget Repair", "Hyderabad", 2, settings, Config(batch_size=4, candidate_pool=12),
                       profiles_dir=str(tmp_path / "profiles"), out_dir=str(tmp_path / "out"), llm=llm,
                       search=lambda q, k, c: places, echo=lambda *a, **k: None)
    from bdagent.db import Store

    bs = Store(settings.db_path).businesses(run.id)
    checked = [b for b in bs if "verify" in b.stage_done]
    assert len(checked) == 4  # the first batch already gave 2 verified rows
    assert sum(b.status == "verified" for b in bs) >= 2
    assert {b.name for b in checked} == {f"Fixit {i} Mobile Repair" for i in (9, 10, 11, 12)}  # most-reviewed first
    assert sum(1 for c in llm.calls if c[0] == "Extracted") == 4
