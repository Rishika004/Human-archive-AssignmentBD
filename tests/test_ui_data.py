"""Task 2 of the UI plan: the data the screen shows, without Streamlit."""
from datetime import datetime, timezone

from bdagent.models import Business, Contact, Evidence, Message
from bdagent.settings import Settings


def _seed(store):
    run = store.create_run("Repair and Servicing", "Delhi NCR, Hyderabad")
    store.upsert_business(Business(id="a", run_id=run.id, name="Fixit", city="Hyderabad", status="verified", rank=2,
                                   priority="Medium", sub_type="mobile and laptop repair", why="Likely busy."))
    store.upsert_business(Business(id="z", run_id=run.id, name="Zed", city="Delhi NCR", status="verified", rank=1,
                                   priority="High", sub_type="shoe repair", why="Two sources."))
    store.upsert_business(Business(id="n", run_id=run.id, name="Nobody", city="Hyderabad", status="needs_review",
                                   reject_reason="no named decision-maker found"))
    store.upsert_business(Business(id="r", run_id=run.id, name="Sells", city="Hyderabad", status="rejected",
                                   reject_reason='site shows it is not a Repair business: "We sell remotes"'))
    store.upsert_contact(Contact(id="c", business_id="a", role="primary", name="Ravi Kumar", title="Owner",
                                 confidence="single_source", sources=["https://fixit.in/about"]))
    store.upsert_contact(Contact(id="d", business_id="z", role="primary", name="Zara Ali", title="Founder",
                                 confidence="verified", sources=["https://zed.in", "https://in.linkedin.com/in/z"]))
    store.add_evidence("a", Evidence(field="person", value="Ravi Kumar | Owner", source_url="https://fixit.in/about",
                                     quote="Ravi Kumar, Owner", verified=True))
    store.add_evidence("a", Evidence(field="service", value="screens", source_url="https://fixit.in/",
                                     quote="we fix screens", verified=False))
    for ch, step, body in (("email", 0, "Hi Ravi"), ("linkedin_invite", 0, "Note"), ("linkedin_dm", 6, "DM"),
                           ("email", 3, "Bump")):
        store.add_message(Message(id=f"{ch}{step}", contact_id="c", business_id="a", channel=ch, step=step,
                                  subject="Paid filming" if ch == "email" else None, body=body))
    return run


def test_result_rows_ranked_only_in_order(store):
    from bdagent.ui.data import result_rows

    run = _seed(store)
    rows = result_rows(store, run.id)
    assert [r["business"] for r in rows] == ["Zed", "Fixit"]
    assert rows[1] == {"rank": 2, "priority": "Medium", "business": "Fixit", "city": "Hyderabad",
                       "type": "mobile and laptop repair", "contact": "Ravi Kumar", "title": "Owner", "sources": 1,
                       "why": "Likely busy.", "business_id": "a"}


def test_evidence_rows_carry_quote_link_and_check(store):
    from bdagent.ui.data import evidence_rows

    _seed(store)
    rows = evidence_rows(store, "a")
    assert rows[0] == {"field": "person", "value": "Ravi Kumar | Owner", "quote": "Ravi Kumar, Owner",
                       "source_url": "https://fixit.in/about", "checked": True}
    assert rows[1]["checked"] is False


def test_other_rows_give_reasons(store):
    from bdagent.ui.data import other_rows

    run = _seed(store)
    assert other_rows(store, run.id, "needs_review") == [
        {"business": "Nobody", "city": "Hyderabad", "reason": "no named decision-maker found"}]
    assert "We sell remotes" in other_rows(store, run.id, "rejected")[0]["reason"]


def test_outreach_groups_step0_drafts(store):
    from bdagent.ui.data import outreach

    run = _seed(store)
    out = outreach(store, run.id)
    assert len(out) == 1
    o = out[0]
    assert (o["business"], o["contact"], o["sources"]) == ("Fixit", "Ravi Kumar", 1)
    assert (o["email_subject"], o["email_body"], o["linkedin_note"], o["linkedin_dm"]) == (
        "Paid filming", "Hi Ravi", "Note", "DM")
    assert o["approved"] is False and o["sent"] is False


def test_outreach_shows_sent(store):
    from bdagent.ui.data import outreach

    run = _seed(store)
    m = next(m for m in store.messages(run.id) if m.id == "email0")
    m.approved, m.sent_at = True, datetime.now(timezone.utc)
    store.update_message(m)
    assert outreach(store, run.id)[0]["sent"] is True


def test_run_choices_label_and_order(store):
    from bdagent.ui.data import run_choices

    old = store.create_run("Diagnostic labs", "Pune")
    run = _seed(store)
    choices = run_choices(store)
    assert [c[0] for c in choices] == [run.id, old.id]
    assert choices[0][1].startswith("Repair and Servicing · Delhi NCR, Hyderabad · 2 rows · ")
    assert "0 rows" in choices[1][1]


def test_result_rows_empty_for_unranked_run(store):
    from bdagent.ui.data import result_rows

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="q", run_id=run.id, name="Q", city="Hyderabad"))
    assert result_rows(store, run.id) == []


def test_send_blockers_name_missing_settings(monkeypatch):
    from bdagent.ui import data

    assert data.send_blockers(Settings(_env_file=None)) == ["TEST_EMAIL", "TEST_LINKEDIN_URL"]
    assert data.send_blockers(Settings(_env_file=None, test_email="a@b.c", test_linkedin_url="https://x")) == []
    monkeypatch.setattr(data.shutil, "which", lambda name: None)
    assert data.voice_blockers(Settings(_env_file=None)) == ["TEST_PHONE", "WASENDER_API_KEY", "ffmpeg"]
