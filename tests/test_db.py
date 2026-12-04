from datetime import datetime, timezone

from bdagent.db import Store
from bdagent.models import Business, Contact, Event, Evidence, Message


def _store(tmp_path):
    return Store(str(tmp_path / "t.db"))


def test_run_roundtrip_and_counters(tmp_path):
    s = _store(tmp_path)
    run = s.create_run("repair", "Hyderabad")
    s.bump_counter(run.id, "places_calls")
    s.bump_counter(run.id, "places_calls")
    got = s.get_run(run.id)
    assert got.industry == "repair" and got.counters["places_calls"] == 2
    assert s.latest_run().id == run.id


def test_business_roundtrip_and_status_filter(tmp_path):
    s = _store(tmp_path)
    run = s.create_run("repair", "Hyderabad")
    b1 = Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad", tasks=["soldering"], score_breakdown={"sites": 0.5})
    b2 = Business(id="b2", run_id=run.id, name="Other", city="Hyderabad", status="verified")
    s.upsert_business(b1)
    s.upsert_business(b2)
    b1.num_sites = 3
    s.upsert_business(b1)
    all_ = {b.id: b for b in s.businesses(run.id)}
    assert all_["b1"].num_sites == 3 and all_["b1"].tasks == ["soldering"]
    assert [b.id for b in s.businesses(run.id, status="verified")] == ["b2"]


def test_evidence_and_verified_flag(tmp_path):
    s = _store(tmp_path)
    ev = Evidence(field="person", value="Ravi | Owner", source_url="https://a.in/about", quote="Ravi, Owner")
    s.add_evidence("b1", ev)
    s.set_evidence_verified("b1", "person", "https://a.in/about", True)
    got = s.evidence("b1")
    assert len(got) == 1 and got[0].verified is True


def test_page_cache(tmp_path):
    s = _store(tmp_path)
    assert s.page("https://a.in") is None
    s.cache_page("https://a.in", "hello")
    assert s.page("https://a.in") == "hello"


def test_contact_message_event_roundtrip(tmp_path):
    s = _store(tmp_path)
    run = s.create_run("repair", "Hyderabad")
    c = Contact(id="c1", business_id="b1", role="primary", name="Ravi", confidence="verified", sources=["u1", "u2"])
    s.upsert_contact(c)
    assert s.contacts("b1")[0].sources == ["u1", "u2"]
    s.upsert_business(Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad"))
    m = Message(id="m1", contact_id="c1", business_id="b1", channel="email", step=0, body="hi")
    s.add_message(m)
    m.sent_at = datetime.now(timezone.utc)
    s.update_message(m)
    assert s.messages(run.id, channel="email")[0].sent_at is not None
    s.add_event(Event(message_id="m1", business_id="b1", type="sent", payload={"a": 1}, at=datetime.now(timezone.utc)))
    assert s.events("b1")[0].payload == {"a": 1}


def test_suppression(tmp_path):
    s = _store(tmp_path)
    assert not s.is_suppressed("x@y.in")
    s.suppress("x@y.in", "optout")
    assert s.is_suppressed("x@y.in")
