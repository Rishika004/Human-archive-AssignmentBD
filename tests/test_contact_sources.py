"""Hunter emails: only ones Hunter found on a page, and only after we see them on that page ourselves."""
import httpx
import pytest
import respx

from bdagent.emails import find_emails
from bdagent.models import Business, Contact
from bdagent.settings import Settings
from bdagent.sources.hunter import HunterLimit, hunter_emails

HUNTER = "https://api.hunter.io/v2/domain-search"


def _hunter(*emails):
    return httpx.Response(200, json={"data": {"emails": list(emails)}, "meta": {"results": len(emails)}})


def _email(value, first, last, *sources, position="Owner"):
    return {"value": value, "type": "personal", "provenance": "found", "first_name": first, "last_name": last,
            "position": position, "sources": [{"uri": u, "still_on_page": on} for u, on in sources]}


@respx.mock
def test_hunter_asks_only_for_found_personal_emails_and_keeps_ones_still_on_a_page(store):
    route = respx.get(HUNTER).mock(return_value=_hunter(
        _email("ravi@fixit.in", "Ravi", "Kumar", ("https://fixit.in/team", True)),
        _email("old@fixit.in", "Old", "Person", ("https://fixit.in/2019", False))))
    with httpx.Client() as c:
        out = hunter_emails("fixit.in", "key", c, store)
    assert [(e["email"], e["sources"]) for e in out] == [("ravi@fixit.in", ["https://fixit.in/team"])]
    params = route.calls[0].request.url.params
    assert params["domain"] == "fixit.in" and params["provenance"] == "found" and params["type"] == "personal"
    assert int(params["limit"]) <= 10  # the free plan allows at most 10
    with httpx.Client() as c:
        hunter_emails("fixit.in", "key", c, store)
    assert route.call_count == 1  # cached: a repeat lookup spends no credits


@respx.mock
def test_hunter_out_of_credits_raises_hunter_limit(store):
    respx.get(HUNTER).mock(return_value=httpx.Response(429, json={"errors": [{"details": "usage limit"}]}))
    with httpx.Client() as c, pytest.raises(HunterLimit):
        hunter_emails("fixit.in", "key", c, store)


def _ranked(store, n=1):
    run = store.create_run("r", "Hyderabad")
    for i in range(n):
        store.upsert_business(Business(id=f"b{i}", run_id=run.id, name=f"Fixit {i}", city="Hyderabad",
                                       website=f"https://fixit{i}.in/", rank=i + 1, status="verified"))
        store.upsert_contact(Contact(id=f"c{i}", business_id=f"b{i}", role="primary", name="Ravi Kumar",
                                     title="Owner", email=f"info@fixit{i}.in", email_status="generic"))
    return run


@respx.mock
def test_find_emails_keeps_an_email_only_after_seeing_it_on_the_page(store):
    run = _ranked(store)
    respx.get(HUNTER).mock(return_value=_hunter(_email("ravi@fixit0.in", "Ravi", "Kumar", ("https://fixit0.in/team", True))))
    respx.get("https://fixit0.in/team").mock(return_value=httpx.Response(
        200, text="<html><body>Ravi Kumar, Owner - ravi@fixit0.in</body></html>", headers={"content-type": "text/html"}))
    with httpx.Client() as c:
        n = find_emails(run, store, Settings(_env_file=None, hunter_api_key="key"), c, max_lookups=5)
    c0 = store.contacts("b0")[0]
    assert n == 1 and c0.email == "ravi@fixit0.in" and c0.email_status == "found"
    ev = [e for e in store.evidence("b0") if e.field == "email"]
    assert [(e.value, e.source_url) for e in ev] == [("ravi@fixit0.in", "https://fixit0.in/team")]


@respx.mock
def test_find_emails_drops_an_email_the_page_does_not_show(store):
    run = _ranked(store)
    respx.get(HUNTER).mock(return_value=_hunter(_email("ravi@fixit0.in", "Ravi", "Kumar", ("https://fixit0.in/team", True))))
    respx.get("https://fixit0.in/team").mock(return_value=httpx.Response(
        200, text="<html><body>Our team</body></html>", headers={"content-type": "text/html"}))
    with httpx.Client() as c:
        assert find_emails(run, store, Settings(_env_file=None, hunter_api_key="key"), c, max_lookups=5) == 0
    assert store.contacts("b0")[0].email == "info@fixit0.in"


@respx.mock
def test_find_emails_ignores_an_email_for_someone_else(store):
    run = _ranked(store)
    respx.get(HUNTER).mock(return_value=_hunter(_email("anil@fixit0.in", "Anil", "Shah", ("https://fixit0.in/team", True))))
    with httpx.Client() as c:
        assert find_emails(run, store, Settings(_env_file=None, hunter_api_key="key"), c, max_lookups=5) == 0


@respx.mock
def test_find_emails_spends_lookups_on_the_top_rows_first_and_stops_at_the_cap(store):
    run = _ranked(store, n=3)
    route = respx.get(HUNTER).mock(return_value=_hunter())
    with httpx.Client() as c:
        find_emails(run, store, Settings(_env_file=None, hunter_api_key="key"), c, max_lookups=2)
    assert [r.request.url.params["domain"] for r in route.calls] == ["fixit0.in", "fixit1.in"]


@respx.mock
def test_find_emails_stops_quietly_when_credits_run_out(store):
    run = _ranked(store, n=2)
    route = respx.get(HUNTER).mock(return_value=httpx.Response(429))
    with httpx.Client() as c:
        assert find_emails(run, store, Settings(_env_file=None, hunter_api_key="key"), c, max_lookups=5) == 0
    assert route.call_count == 1


def test_find_emails_does_nothing_without_a_key(store):
    run = _ranked(store)
    assert find_emails(run, store, Settings(_env_file=None), None, max_lookups=5) == 0
