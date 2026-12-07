from datetime import datetime, timedelta, timezone

import httpx
import respx

from bdagent.followup import run_followup, should_stop
from bdagent.models import Business, Contact, Event, Message
from bdagent.settings import Config

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


class FakeEmail:
    def __init__(self, reply=False):
        self.sent, self.reply = [], reply

    def send(self, to, subject, body, thread_id=None):
        self.sent.append((to, subject, body))
        return "m", thread_id or "t1"

    def replies_since(self, thread_id, after):
        return self.reply

    def bounced(self, thread_id):
        return False


class FakeLinkedIn:
    def __init__(self, reply=False):
        self.dms, self.invites, self.reply = [], [], reply

    def is_connected(self, url):
        return True

    def invite(self, url, note):
        self.invites.append(url)
        return "i"

    def send_dm(self, url, text):
        self.dms.append(text)
        return "chat1"

    def has_reply(self, chat_id, after):
        return self.reply


def _setup(store, priority="High"):
    run = store.create_run("Repair", "Hyderabad")
    store.upsert_business(Business(id="b", run_id=run.id, name="Fixit", city="Hyderabad", rank=1, priority=priority,
                                   phone="+919000000000"))
    store.upsert_contact(Contact(id="c", business_id="b", role="primary", name="Ravi", email="r@fixit.in",
                                 email_status="found", linkedin_url="https://in.linkedin.com/in/r"))
    sent = NOW
    store.add_message(Message(id="e0", contact_id="c", business_id="b", channel="email", step=0, subject="Hi",
                              body="Hello", approved=True, sent_at=sent, thread_id="t1"))
    store.add_message(Message(id="l0", contact_id="c", business_id="b", channel="linkedin_invite", step=0,
                              body="Note", approved=True, sent_at=sent, thread_id="chat1"))
    for mid, ch, step in [("e3", "email", 3), ("d6", "linkedin_dm", 6), ("e10", "email", 10)]:
        store.add_message(Message(id=mid, contact_id="c", business_id="b", channel=ch, step=step,
                                  subject="Re: Hi" if ch == "email" else None, body=mid, approved=True))
    return run


def _go(store, settings, days, em=None, li=None):
    em, li = em or FakeEmail(), li or FakeLinkedIn()
    out = run_followup(store, settings, Config(), live=False, simulate_days=days, now=NOW,
                       senders={"email": em, "linkedin": li}, sleep=lambda s: None)
    return out, em, li


def test_should_stop():
    e = lambda t: Event(business_id="b", type=t, at=NOW)  # noqa: E731
    assert should_stop([e("optout")]) == "optout"
    assert should_stop([e("sent"), e("reply")]) == "reply"
    assert should_stop([e("sent")]) is None


def test_linkedin_reply_cancels_pending_email(store, settings_with_tests):
    run = _setup(store)
    out, em, _ = _go(store, settings_with_tests, 3, li=FakeLinkedIn(reply=True))
    assert em.sent == [] and out["stopped"] == 1
    assert all(m.cancelled for m in store.messages(run.id) if not m.sent_at)


def test_day3_sends_bump_not_day6_dm(store, settings_with_tests):
    _setup(store)
    out, em, li = _go(store, settings_with_tests, 3)
    assert [s[2].split("\n\n", 1)[-1] for s in em.sent] == ["e3"] and li.dms == []  # after the test-send note


def test_after_day10_nothing_left(store, settings_with_tests):
    run = _setup(store)
    _go(store, settings_with_tests, 3)
    _go(store, settings_with_tests, 6)
    _go(store, settings_with_tests, 10)
    _, em, li = _go(store, settings_with_tests, 14)
    assert em.sent == [] and li.dms == []
    assert all(m.sent_at for m in store.messages(run.id) if m.channel != "callflow_call")


def test_callflow_disabled_is_skipped(store, settings_with_tests):
    _setup(store)
    out, _, _ = _go(store, settings_with_tests, 2)
    assert out["callflow_pushed"] == 0


@respx.mock
def test_callflow_day2_push_for_high_priority(store, settings_with_tests):
    run = _setup(store)
    s = settings_with_tests.model_copy(update={"callflow_api_key": "ck", "callflow_campaign_id": "cmp",
                                               "callflow_base_url": "https://cf.test"})
    store.set_counter(run.id, "handoff", "callflow")
    respx.post("https://cf.test/v1/campaigns/cmp/leads").mock(return_value=httpx.Response(202, json={"leadId": "L1"}))
    respx.get("https://cf.test/v1/leads/L1/result").mock(return_value=httpx.Response(200, json={"data": {
        "disposition": "goal_achieved", "analysis": {"evaluation": {}, "extraction": {}}}}))
    with httpx.Client() as c:
        out = run_followup(store, s, Config(), live=False, simulate_days=1, now=NOW, client=c,
                           senders={"email": FakeEmail(), "linkedin": FakeLinkedIn()}, sleep=lambda s: None)
        assert out["callflow_pushed"] == 0  # day 1: too early
        out = run_followup(store, s, Config(), live=False, simulate_days=2, now=NOW, client=c,
                           senders={"email": FakeEmail(), "linkedin": FakeLinkedIn()}, sleep=lambda s: None)
        assert out["callflow_pushed"] == 1
        out = run_followup(store, s, Config(), live=False, simulate_days=3, now=NOW, client=c,
                           senders={"email": FakeEmail(), "linkedin": FakeLinkedIn()}, sleep=lambda s: None)
    assert any(e.type == "callflow_goal" for e in store.events("b"))
    assert all(m.cancelled for m in store.messages(run.id) if not m.sent_at)  # goal reached → stop


@respx.mock
def test_callflow_needs_handoff_flag_on_run(store, settings_with_tests):
    _setup(store)
    s = settings_with_tests.model_copy(update={"callflow_api_key": "ck", "callflow_campaign_id": "cmp",
                                               "callflow_base_url": "https://cf.test"})
    route = respx.post("https://cf.test/v1/campaigns/cmp/leads").mock(
        return_value=httpx.Response(202, json={"leadId": "L1"}))
    with httpx.Client() as c:
        run_followup(store, s, Config(), live=False, simulate_days=2, now=NOW, client=c,
                     senders={"email": FakeEmail(), "linkedin": FakeLinkedIn()}, sleep=lambda s: None)
    assert not route.called
