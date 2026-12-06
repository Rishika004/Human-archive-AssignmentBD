import httpx
import respx

from bdagent.contacts import find_contacts, pick_contacts
from bdagent.models import Business, Evidence
from bdagent.profile import Profile
from bdagent.settings import Settings
from bdagent.sources.email_finder import guess_emails, has_mx
from bdagent.sources.mca import parse_directors

TITLES = ["Founder", "Owner", "Director", "Operations Manager"]


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"mobile and laptop repair": 1.0},
                   queries=["q {locality}"], localities={"Hyderabad": ["Ameerpet"]},
                   tasks={}, decision_titles=TITLES, angle="a")


def test_pick_contacts_merges_sources_and_ranks_by_title():
    people = [
        Evidence(field="person", value="Rajesh Kumar | Director", source_url="https://www.zaubacorp.com/c/FIXIT", quote="RAJESH KUMAR"),
        Evidence(field="person", value="Rajesh Kumar | Founder", source_url="https://in.linkedin.com/in/rajesh", quote="Rajesh Kumar - Founder - Fixit | LinkedIn"),
        Evidence(field="person", value="Sita Rao | Operations Manager", source_url="https://fixit.in/team", quote="Sita Rao, Operations Manager"),
    ]
    out = pick_contacts(people, TITLES)
    assert out[0][0] == "Rajesh Kumar" and out[0][1] == "Founder" and len(out[0][2]) == 2
    assert out[1][0] == "Sita Rao"


def test_pick_contacts_strips_honorifics_when_merging():
    people = [
        Evidence(field="person", value="Sh. Ramesh Gupta | Owner", source_url="https://a.in/", quote="q"),
        Evidence(field="person", value="Ramesh Gupta | Proprietor", source_url="https://in.linkedin.com/in/r", quote="q"),
    ]
    assert len(pick_contacts(people, TITLES)) == 1


def test_guess_emails():
    assert guess_emails("Rajesh Kumar", "fixit.in") == ["rajesh@fixit.in", "rajesh.kumar@fixit.in", "rajeshk@fixit.in"]


def test_guess_emails_single_name_and_non_ascii():
    assert guess_emails("Rajésh", "fixit.in") == ["rajesh@fixit.in"]
    assert guess_emails("राजेश", "fixit.in") == []


@respx.mock
def test_has_mx_true_and_false(store):
    respx.get("https://dns.google/resolve", params={"name": "fixit.in", "type": "MX"}).mock(
        return_value=httpx.Response(200, json={"Status": 0, "Answer": [{"type": 15, "data": "10 mx.fixit.in."}]}))
    respx.get("https://dns.google/resolve", params={"name": "nomx.in", "type": "MX"}).mock(
        return_value=httpx.Response(200, json={"Status": 0}))
    with httpx.Client() as c:
        assert has_mx("fixit.in", c, store) is True
        assert has_mx("nomx.in", c, store) is False
    # cached: no more HTTP needed
    assert has_mx("fixit.in", None, store, offline=True) is True


def test_parse_directors_from_zauba_text():
    text = ("Director Details\nDIN Director Name Designation Appointment Date\n"
            "01234567 RAJESH KUMAR Director 12 March 2015\n07654321 SUNITA DEVI Additional Director 01 April 2019\n")
    ev = parse_directors(text, "https://www.zaubacorp.com/company/FIXIT/U1")
    assert [e.value for e in ev] == ["Rajesh Kumar | Director", "Sunita Devi | Additional Director"]
    assert ev[0].quote.startswith("01234567 RAJESH KUMAR")


def _setup(store, run, website="https://nomx.in/"):
    b = Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad", website=website,
                 phone="+919000000000", stage_done=["discover", "enrich"])
    store.upsert_business(b)
    store.add_evidence("b1", Evidence(field="person", value="Ravi Kumar | Owner", source_url=website, quote="Ravi Kumar, Owner"))
    store.add_evidence("b1", Evidence(field="email", value="info@nomx.in", source_url=website, quote="info@nomx.in"))
    store.cache_page(website, "Ravi Kumar, Owner. Write to info@nomx.in")
    return b


@respx.mock
def test_no_mx_falls_back_to_generic_and_no_serper_key_skips_linkedin(store):
    run = store.create_run("r", "Hyderabad")
    _setup(store, run)
    respx.get("https://dns.google/resolve").mock(return_value=httpx.Response(200, json={"Status": 0}))
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None), c)
    cs = store.contacts("b1")
    assert len(cs) == 1 and cs[0].role == "primary" and cs[0].name == "Ravi Kumar"
    assert cs[0].email == "info@nomx.in" and cs[0].email_status == "generic"
    assert "contacts" in store.business("b1").stage_done


@respx.mock
def test_never_guesses_an_email_even_when_the_domain_takes_mail(store):
    run = store.create_run("r", "Hyderabad")
    _setup(store, run, website="https://fixit.in/")
    respx.get("https://dns.google/resolve").mock(
        return_value=httpx.Response(200, json={"Status": 0, "Answer": [{"type": 15, "data": "10 mx."}]}))
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None), c)
    c0 = store.contacts("b1")[0]
    assert c0.email == "info@nomx.in" and c0.email_status == "generic"  # from the site, not ravi@fixit.in


@respx.mock
def test_uses_a_personal_email_only_when_it_is_on_the_saved_page(store):
    run = store.create_run("r", "Hyderabad")
    _setup(store, run)
    store.add_evidence("b1", Evidence(field="email", value="ravi@nomx.in", source_url="https://nomx.in/",
                                      quote="Contact Ravi: ravi@nomx.in"))  # quote is not on the page
    respx.get("https://dns.google/resolve").mock(return_value=httpx.Response(200, json={"Status": 0}))
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None), c)
    assert store.contacts("b1")[0].email == "info@nomx.in"
    store.cache_page("https://nomx.in/", "Ravi Kumar, Owner. Write to info@nomx.in. Contact Ravi: ravi@nomx.in")
    b = store.business("b1")
    b.stage_done.remove("contacts")
    store.upsert_business(b)
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None), c, only={"b1"})
    c0 = store.contacts("b1")[0]
    assert c0.email == "ravi@nomx.in" and c0.email_status == "found"


@respx.mock
def test_linkedin_people_filters_other_companies(store):
    run = store.create_run("r", "Hyderabad")
    _setup(store, run)
    respx.get("https://dns.google/resolve").mock(return_value=httpx.Response(200, json={"Status": 0}))
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Ravi Kumar - Founder - Fixit Mobile | LinkedIn", "link": "https://in.linkedin.com/in/ravik", "snippet": "Hyderabad"},
        {"title": "Anil Shah - CEO - Totally Different Co | LinkedIn", "link": "https://in.linkedin.com/in/anil", "snippet": "Mumbai"},
    ]}))
    with httpx.Client() as c:
        find_contacts(run, profile(), store, Settings(_env_file=None, serper_api_key="k"), c)
    names = [c.name for c in store.contacts("b1")]
    assert "Anil Shah" not in names
    primary = store.contacts("b1")[0]
    assert primary.name == "Ravi Kumar" and primary.linkedin_url == "https://in.linkedin.com/in/ravik"
    assert len(primary.sources) == 2
    assert store.page("https://in.linkedin.com/in/ravik") == "Ravi Kumar - Founder - Fixit Mobile | LinkedIn"
