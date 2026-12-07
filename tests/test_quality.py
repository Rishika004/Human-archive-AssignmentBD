"""Quality fixes from the speed-test run: shop type from the shop's own site, non-targets dropped,
and a code check on the why sentence."""
import httpx
import respx

from bdagent.contacts import linkedin_people
from bdagent.models import Business, Contact
from bdagent.profile import Profile
from bdagent.settings import Settings

SITE = ("Abhishek Computer, Hyderabad. We repair laptops and desktops, replace screens and keyboards. "
        "Walk in for chip level repair. ") * 4
DOCTOR = ("Medify Health. Online doctor consultation and home care services in Hyderabad. "
          "Book a blood test or ECG at home. ") * 4


def profile():
    return Profile(industry="Repair and Servicing", slug="repair", queries=["q {locality}"],
                   sub_types={"mobile and laptop repair": 1.0, "two-wheeler service": 0.85,
                              "appliance service centre": 0.9},
                   localities={"Hyderabad": ["Ameerpet"]}, decision_titles=["Owner"], angle="Paid hours.",
                   tasks={"mobile and laptop repair": ["replacing laptop screens"],
                          "two-wheeler service": ["engine oil changes"]},
                   default_techs_per_site={"mobile and laptop repair": 4, "two-wheeler service": 6})


def _business(store, text, sub_type="two-wheeler service"):
    run = store.create_run("r", "Hyderabad")
    store.cache_page("https://shop.in/", text)
    store.cache_page("links:https://shop.in/", "[]")
    store.upsert_business(Business(id="b", run_id=run.id, name="Shop", city="Hyderabad", website="https://shop.in/",
                                   sub_type=sub_type, place_id="p"))
    return run


def _enrich(store, run, answer):
    from bdagent.enrich import enrich
    from tests.conftest import FakeLLM

    llm = FakeLLM({"Extracted": answer})
    enrich(run, profile(), store, Settings(_env_file=None), llm, None, offline=True)
    return store.business("b"), llm


def test_shop_type_comes_from_its_own_site_when_quoted(store):
    run = _business(store, SITE)
    b, llm = _enrich(store, run, {"facts": [], "sub_type": "mobile and laptop repair",
                                  "sub_type_quote": "We repair laptops and desktops"})
    assert b.sub_type == "mobile and laptop repair"
    assert b.tasks == ["replacing laptop screens"]
    prompt = llm.calls[0][1]
    assert "two-wheeler service" in prompt and "mobile and laptop repair" in prompt  # the choices are listed


def test_shop_type_unchanged_when_quote_is_not_on_the_page(store):
    run = _business(store, SITE)
    b, _ = _enrich(store, run, {"facts": [], "sub_type": "mobile and laptop repair",
                                "sub_type_quote": "We are Hyderabad's biggest laptop chain"})
    assert b.sub_type == "two-wheeler service"


def test_shop_type_must_be_one_of_the_profile_types(store):
    run = _business(store, SITE)
    b, _ = _enrich(store, run, {"facts": [], "sub_type": "computer shop", "sub_type_quote": "We repair laptops"})
    assert b.sub_type == "two-wheeler service"


def test_site_showing_it_is_not_this_industry_is_rejected_with_the_quote(store):
    run = _business(store, DOCTOR, sub_type="appliance service centre")
    b, _ = _enrich(store, run, {"facts": [], "sub_type": "none",
                                "sub_type_quote": "Online doctor consultation and home care services"})
    assert b.status == "rejected"
    assert "Online doctor consultation" in b.reject_reason


def test_not_this_industry_needs_a_real_quote(store):
    run = _business(store, SITE)
    b, _ = _enrich(store, run, {"facts": [], "sub_type": "none", "sub_type_quote": "We sell insurance"})
    assert b.status != "rejected"


def test_discover_types_by_name_before_search_phrase():
    from bdagent.discover import type_of

    p = profile()
    assert type_of("Sharma Laptop Clinic", [], "bike service centre Ameerpet", p) == "mobile and laptop repair"
    assert type_of("Sharma Enterprises", [], "two wheeler service Ameerpet", p) == "two-wheeler service"  # fallback


def _contact():
    return Contact(id="c", business_id="b", role="primary", name="Vijay Garg", title="Managing Director",
                   confidence="single_source", sources=["https://in.linkedin.com/in/v"])


def _b(**kw):
    return Business(id="b", run_id="r", name="Kanta Enterprises", city="Delhi NCR", sub_type="two-wheeler service",
                    tasks=["engine oil changes"], worker_estimate=6,
                    worker_method="1 sites × 6 techs (sub-type default)", **kw)


def test_why_stating_typical_tasks_as_fact_is_replaced():
    from bdagent.draft import checked_why

    bad = "Kanta Enterprises employs technicians doing engine oil changes, a strong fit."
    out = checked_why(bad, _b(), [_contact()])
    assert out != bad and "engine oil changes" not in out.split(";")[0]


def test_why_stating_estimated_worker_count_as_fact_is_replaced():
    from bdagent.draft import checked_why

    assert checked_why("The shop has 6 hands-on workers.", _b(), [_contact()]) != "The shop has 6 hands-on workers."


def test_hedged_why_is_kept():
    from bdagent.draft import checked_why

    good = "Kanta Enterprises likely does engine oil changes every day. It typically has about 6 technicians."
    assert checked_why(good, _b(), [_contact()]) == good


def test_why_naming_the_person_is_replaced():
    from bdagent.draft import checked_why

    assert "Vijay" not in checked_why("Vijay Garg runs a busy shop.", _b(), [_contact()])


def test_other_repair_type_is_kept_not_rejected(store):
    run = _business(store, "Printerwala, Hyderabad's leading printer repair and service company. " * 5)
    b, _ = _enrich(store, run, {"facts": [], "sub_type": "other",
                                "sub_type_quote": "Hyderabad's leading printer repair and service company"})
    assert b.status != "rejected" and b.sub_type == "two-wheeler service"


def test_type_prompt_separates_none_from_other(store):
    run = _business(store, SITE)
    _, llm = _enrich(store, run, {"facts": []})
    from bdagent.enrich import SYSTEM

    assert '"other"' in SYSTEM and '"none"' in SYSTEM


def test_shipped_profile_has_printer_and_camera_repair():
    from bdagent.profile import load_profile

    p = load_profile("Repair and Servicing", "profiles")
    for st in ("printer and office-equipment repair", "camera repair"):
        assert st in p.sub_types and p.tasks.get(st) and p.default_techs_per_site.get(st)


def _person(value, url="https://shop.in/about"):
    from bdagent.models import Evidence

    return Evidence(field="person", value=value, source_url=url, quote=value.split("|")[0])


def test_company_names_are_not_people():
    from bdagent.contacts import pick_contacts

    picked = pick_contacts([_person("Anika international | Founder"), _person("HDU Healthcare Pvt Ltd | Director"),
                            _person("Anuj Katiyar | Founder")], ["Founder", "Owner"])
    assert [p[0] for p in picked] == ["Anuj Katiyar"]


def test_one_word_name_is_not_primary_when_a_full_name_exists():
    from bdagent.contacts import pick_contacts

    picked = pick_contacts([_person("Abdul | Director"), _person("Ravi Kumar | Operations Manager")],
                           ["Founder", "Director", "Operations Manager"])
    assert [p[0] for p in picked] == ["Ravi Kumar", "Abdul"]


def test_one_word_name_kept_when_it_is_all_we_have():
    from bdagent.contacts import pick_contacts

    assert [p[0] for p in pick_contacts([_person("Abdul | Director")], ["Director"])] == ["Abdul"]



# ---------------- 50-row run fixes ----------------

def _typed_profile(**extra):
    p = profile()
    return p.model_copy(update={"sub_types": {**p.sub_types, "camera repair": 0.7}, **extra})


def test_generic_words_like_service_do_not_decide_the_type():
    from bdagent.discover import type_of

    p = _typed_profile()
    assert type_of("Sri Durga Digital Camera Service", [], "camera repair Ameerpet", p) == "camera repair"
    assert type_of("Sri Durga Digital Camera Service", [], "mobile repair shop Ameerpet", p) == "camera repair"
    assert type_of("DIGI HOUSE", [], "mobile phone service centre Ameerpet", p) == "mobile and laptop repair"


def test_profile_type_words_identify_a_type():
    from bdagent.discover import type_of

    p = _typed_profile(type_words={"two-wheeler service": ["bike", "scooter", "motorcycle"]})
    assert type_of("Raju Bike Point", [], "mobile repair shop Ameerpet", p) == "two-wheeler service"


def test_junior_titles_are_not_taken_as_the_decision_maker():
    from bdagent.contacts import pick_contacts
    from bdagent.models import Evidence

    def person(v):
        return Evidence(field="person", value=v, source_url="https://in.linkedin.com/in/x", quote=v)
    titles = ["Founder", "Owner", "Proprietor", "Director"]
    assert pick_contacts([person("Yaswanth T | Deputy Manager")], titles) == []
    picked = pick_contacts([person("Sunil Rao | Senior Engineer"), person("Ravi Kumar | Owner")], titles)
    assert [n for n, _, _ in picked] == ["Ravi Kumar"]
    assert [n for n, _, _ in pick_contacts([person("Vijay Garg | Chief Executive Officer")], titles)] == ["Vijay Garg"]
    assert [n for n, _, _ in pick_contacts([person("Imran Khan | ")], titles)] == ["Imran Khan"]  # unknown title kept


def test_website_template_placeholder_names_are_not_people():
    from bdagent.contacts import pick_contacts
    from bdagent.models import Evidence

    ev = [Evidence(field="person", value=v, source_url="https://mfix.in/about", quote=v)
          for v in ("Daniel carter | Founder & CEO", "Esther Howard | Owner", "Jane Doe | Director")]
    assert pick_contacts(ev, ["Founder", "Owner"]) == []


# ---------------- brand pages, institutes, wrong LinkedIn matches ----------------

def test_brand_or_dealer_locator_page_is_not_the_shops_own_site():
    from bdagent.discover import brand_page

    assert brand_page("Hero Cycles Authorised Dealer - RK Cycle Traders India", "https://www.herocycles.com/")
    assert brand_page("Okinawa", "https://dealers.okinawascooters.com/okinawa-green-energy-motors")
    assert brand_page("Firefox Bikes", "https://stores.firefoxlife.com/firefox-bikes-rajesh-cycle")
    assert brand_page("EPSON SERVICE CENTER", "https://www.epson.co.in/")
    assert brand_page("Mobile Point", "https://www.samsung.com/in/support/service-center/")
    # the shop's own site, even when it services a brand
    assert not brand_page("Apple Authorised Service Provider - Conquer Ameerpet", "http://www.vconquer.com/")
    assert not brand_page("World of Watches", "https://www.worldofwatchesindia.com/stores/mgf-metropolitan-mall")
    assert not brand_page("Sharma Service Center", "https://sharmaservice.in/")


def test_discover_does_not_give_a_dealer_the_brands_website(store):
    from bdagent.discover import discover
    from bdagent.profile import load_profile

    run = store.create_run("r", "Delhi NCR")
    places = [{"id": "p1", "displayName": {"text": "Hero Cycles Authorised Dealer - RK Cycle Traders India"},
               "websiteUri": "https://www.herocycles.com/", "nationalPhoneNumber": "088899 96577",
               "types": ["bicycle_store"], "userRatingCount": 40}]
    p = load_profile("Repair and Servicing", "profiles")
    out = discover(run, "Delhi NCR", p, store, Settings(_env_file=None), None, 10, search=lambda *a: places)
    assert len(out) == 1 and out[0].website is None and out[0].phone == "+918889996577"
    assert out[0].brand_dealer


def test_training_institutes_are_not_targets():
    from bdagent.discover import _is_negative
    from bdagent.profile import load_profile

    p = load_profile("Repair and Servicing", "profiles")
    for name in ("A K INFO INSTITUTE", "HITECH INSTITUTE | Mobile Repairing Institute Delhi",
                 "Screen Fixer Mobile Repairing Institute", "Laptop Repairing Training Centre"):
        assert _is_negative(name, p), name
    assert not _is_negative("Sri Sai Mobiles", p)


def test_profile_labels_are_not_person_names_and_mentors_are_not_decision_makers():
    from bdagent.contacts import pick_contacts
    from bdagent.models import Evidence

    def person(v):
        return Evidence(field="person", value=v, source_url="https://in.linkedin.com/in/x", quote=v)
    titles = ["Founder", "Owner"]
    assert pick_contacts([person("Teachers Ggn Sunil K Garg | Owner")], titles) == []
    assert pick_contacts([person("Bhupinder Nanda | mentor")], titles) == []
    assert [n for n, _, _ in pick_contacts([person("Sunil Garg | Owner")], titles)] == ["Sunil Garg"]


@respx.mock
def test_linkedin_match_on_domain_alone_needs_the_exact_company(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Ryan Lastimosa - Franchise Art Director - Respawn Entertainment | LinkedIn",
         "link": "https://www.linkedin.com/in/ryanlastimosa", "snippet": "Los Angeles. respawn.com"},
        {"title": "Amit Shah - Owner - Respawn | LinkedIn", "link": "https://in.linkedin.com/in/amit",
         "snippet": "Owner at Respawn · respawn.in"},
    ]}))
    with httpx.Client() as c:
        people = linkedin_people("Respawn", "Delhi NCR", "k", c, store, website="http://respawn.in/")
    assert [p.value for p in people] == ["Amit Shah | Owner"]


@respx.mock
def test_linkedin_title_cut_off_at_the_company_is_not_an_exact_match(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Ryan Lastimosa - Franchise Art Director at Respawn ...",
         "link": "https://www.linkedin.com/in/ryanlastimosa",
         "snippet": "Franchise Art Director at Respawn Entertainment. 20 years in AAA game development. respawn"},
    ]}))
    with httpx.Client() as c:
        assert linkedin_people("Respawn", "Delhi NCR", "k", c, store, website="http://respawn.in/") == []


@respx.mock
def test_brand_dealer_gets_no_linkedin_people_searched_by_the_brand_name(store):
    from bdagent.contacts import find_contacts

    run = store.create_run("r", "Delhi NCR")
    store.upsert_business(Business(id="b", run_id=run.id, name="Okinawa", city="Delhi NCR", phone="+919800000000",
                                   brand_dealer=True, stage_done=["discover", "enrich"]))
    route = respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Kenji Sumiyoshi - Executive Director - Okinawa", "link": "https://in.linkedin.com/in/k",
         "snippet": "Okinawa Autotech Pvt Ltd. West Delhi, Delhi, India."}]}))
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None, serper_api_key="k"), c)
    assert not route.called and store.contacts("b") == []
