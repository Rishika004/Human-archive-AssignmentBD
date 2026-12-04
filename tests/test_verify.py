import httpx
import respx

from bdagent.models import Business, Contact, Evidence
from bdagent.settings import Settings
from bdagent.verify import linkedin_ok, normalise_text, person_confidence, quote_supported, verify

MCA = "https://www.zaubacorp.com/company/FIXIT/U1"
LI = "https://in.linkedin.com/in/ravik"
SITE = "https://fixit.in/"


def test_normalise_text_strips_honorifics_and_punctuation():
    assert normalise_text("  Sh. Ramesh   JI, Owner! ") == "ramesh owner"


def test_quote_with_different_spacing_and_case_is_supported():
    assert quote_supported("Team of 12  TECHNICIANS", "Our team of 12 technicians works daily.")


def test_invented_quote_is_not_supported():
    assert not quote_supported("founded by Arjun Mehta in 1998", "Fixit repairs phones in Ameerpet since 2010.")


def test_honorific_name_matches_plain_page():
    assert quote_supported("Sh. Ramesh Ji", "Ramesh, Proprietor")


def test_latin_quote_does_not_match_devanagari_page():
    assert not quote_supported("Ramesh Kumar, Proprietor", "रमेश कुमार, प्रोपराइटर")


def test_empty_quote_or_page_is_not_supported():
    assert not quote_supported("", "anything")
    assert not quote_supported("Ravi", "")


def test_person_confidence_by_source_type():
    assert person_confidence("Ravi", [MCA, LI]) == "verified"
    assert person_confidence("Ravi", [LI]) == "single_source"
    assert person_confidence("Ravi", [LI, "https://www.linkedin.com/in/other"]) == "single_source"
    assert person_confidence("Ravi", []) == "dropped"


@respx.mock
def test_linkedin_ok_cases(store):
    respx.get("https://in.linkedin.com/in/gone").mock(return_value=httpx.Response(404))
    respx.get(LI).mock(return_value=httpx.Response(999))
    store.cache_page(LI, "Ravi Kumar - Founder - Fixit | LinkedIn")
    with httpx.Client() as c:
        assert linkedin_ok(LI, "Ravi Kumar", c, store)
        assert not linkedin_ok("https://in.linkedin.com/in/gone", "Ravi Kumar", c, store)
        assert not linkedin_ok(LI, "Someone Else", c, store)


def _biz(store, run, **kw):
    b = Business(id=kw.pop("id", "b1"), run_id=run.id, name="Fixit", city="Hyderabad", website=SITE,
                 stage_done=["discover", "enrich", "contacts"], **kw)
    store.upsert_business(b)
    return b


def test_mca_plus_linkedin_gives_verified_contact_and_business(store):
    run = store.create_run("r", "Hyderabad")
    _biz(store, run, place_id="p1")
    store.cache_page(MCA, "01234567 RAVI KUMAR Director 12 March 2015")
    store.cache_page(LI, "Ravi Kumar - Founder - Fixit | LinkedIn")
    store.add_evidence("b1", Evidence(field="person", value="Ravi Kumar | Director", source_url=MCA, quote="01234567 RAVI KUMAR Director"))
    store.add_evidence("b1", Evidence(field="person", value="Ravi Kumar | Founder", source_url=LI, quote="Ravi Kumar - Founder - Fixit | LinkedIn"))
    store.upsert_contact(Contact(id="c1", business_id="b1", role="primary", name="Ravi Kumar", title="Founder",
                                 sources=[MCA, LI]))
    counts = verify(run, store, Settings(_env_file=None), None, offline=True)
    assert store.contacts("b1")[0].confidence == "verified"
    assert store.business("b1").status == "verified"
    assert counts["verified"] == 1


def test_invented_person_is_dropped_and_backup_promoted(store):
    run = store.create_run("r", "Hyderabad")
    _biz(store, run, place_id="p1")
    store.cache_page(SITE, "Fixit Mobile Repair. Sita Rao, Operations Manager.")
    store.add_evidence("b1", Evidence(field="person", value="Arjun Mehta | Owner", source_url=SITE, quote="Arjun Mehta, Owner"))
    store.add_evidence("b1", Evidence(field="person", value="Sita Rao | Operations Manager", source_url=SITE, quote="Sita Rao, Operations Manager"))
    store.upsert_contact(Contact(id="c1", business_id="b1", role="primary", name="Arjun Mehta", sources=[SITE]))
    store.upsert_contact(Contact(id="c2", business_id="b1", role="backup", name="Sita Rao", sources=[SITE]))
    verify(run, store, Settings(_env_file=None), None, offline=True)
    cs = store.contacts("b1")
    assert [(c.name, c.role, c.confidence) for c in cs] == [("Sita Rao", "primary", "single_source")]
    assert not [e for e in store.evidence("b1") if e.value.startswith("Arjun") and e.verified]


def test_places_business_without_contacts_needs_review(store):
    run = store.create_run("r", "Hyderabad")
    _biz(store, run, place_id="p1")
    verify(run, store, Settings(_env_file=None), None, offline=True)
    b = store.business("b1")
    assert b.status == "needs_review" and b.reject_reason == "no named decision-maker found"


def test_business_with_no_place_and_no_site_match_is_rejected(store):
    run = store.create_run("r", "Hyderabad")
    _biz(store, run)
    store.cache_page(SITE, "Some unrelated page about cooking.")
    verify(run, store, Settings(_env_file=None), None, offline=True)
    assert store.business("b1").status == "rejected"
