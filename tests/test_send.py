from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from bdagent.models import Business, Contact, Message
from bdagent.safety import LiveSendRefused
from bdagent.send import send_due
from bdagent.send.unipile import UnipileSender
from bdagent.settings import Config, Settings

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


class FakeEmail:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body, thread_id=None):
        self.sent.append((to, subject, body, thread_id))
        return f"m{len(self.sent)}", thread_id or "t1"


class FakeLinkedIn:
    def __init__(self, connected=False):
        self.invites, self.dms, self.connected = [], [], connected

    def is_connected(self, url):
        return self.connected

    def invite(self, url, note):
        self.invites.append((url, note))
        return f"i{len(self.invites)}"

    def send_dm(self, url, text):
        self.dms.append((url, text))
        return f"chat{len(self.dms)}"


def _setup(store, n=1, email="ravi@fixit.in", email_status="found"):
    run = store.create_run("Repair", "Hyderabad")
    for i in range(n):
        bid = f"b{i}"
        store.upsert_business(Business(id=bid, run_id=run.id, name=f"Biz{i}", city="Hyderabad", rank=i + 1))
        store.upsert_contact(Contact(id=f"c{i}", business_id=bid, role="primary", name="Ravi Kumar", email=email,
                                     email_status=email_status, linkedin_url=f"https://in.linkedin.com/in/r{i}"))
        store.add_message(Message(id=f"e{i}", contact_id=f"c{i}", business_id=bid, channel="email", step=0,
                                  subject="Hi", body="Hello", approved=True))
        store.add_message(Message(id=f"l{i}", contact_id=f"c{i}", business_id=bid, channel="linkedin_invite",
                                  step=0, body="Note", approved=True))
        store.add_message(Message(id=f"e3{i}", contact_id=f"c{i}", business_id=bid, channel="email", step=3,
                                  subject="Re: Hi", body="Bump", approved=True))
    return run


def _go(store, run, settings, live=False, now=NOW, li=None, em=None):
    em, li = em or FakeEmail(), li or FakeLinkedIn()
    counts = send_due(run, store, settings, Config(), live=live, now=now,
                      senders={"email": em, "linkedin": li}, sleep=lambda s: None)
    return counts, em, li


def test_safe_mode_sends_to_test_email_and_logs_real(store, settings_with_tests):
    run = _setup(store)
    counts, em, li = _go(store, run, settings_with_tests)
    assert em.sent[0][0] == "me@test.com"
    m = next(m for m in store.messages(run.id) if m.id == "e0")
    assert m.real_recipient == "ravi@fixit.in" and m.actual_recipient == "me@test.com" and m.sent_at
    assert li.invites[0][0] == "https://www.linkedin.com/in/me-test"
    assert counts["email"] == 1  # the day-3 bump is not due yet


def test_day3_bump_goes_in_same_thread_after_three_days(store, settings_with_tests):
    run = _setup(store)
    _go(store, run, settings_with_tests)
    counts, em, _ = _go(store, run, settings_with_tests, now=NOW + timedelta(days=3))
    assert counts["email"] == 1 and em.sent[0][3] == "t1"


def test_invite_cap(store, settings_with_tests):
    run = _setup(store, n=16)
    counts, _, li = _go(store, run, settings_with_tests)
    assert len(li.invites) == 15 and counts["capped"] >= 1


def test_already_connected_invite_becomes_dm(store, settings_with_tests):
    run = _setup(store)
    _, _, li = _go(store, run, settings_with_tests, li=FakeLinkedIn(connected=True))
    assert li.invites == [] and [(u, t.split("\n\n", 1)[-1]) for u, t in li.dms] == [
        ("https://www.linkedin.com/in/me-test", "Note")]  # after the test-send note


def test_suppressed_recipient_skipped(store, settings_with_tests):
    run = _setup(store)
    store.suppress("ravi@fixit.in", "optout")
    _, em, _ = _go(store, run, settings_with_tests)
    assert em.sent == []
    assert any(e.type == "suppressed" for e in store.events("b0"))


def test_live_without_test_phone_refuses_before_sending(store):
    run = _setup(store)
    s = Settings(_env_file=None, test_email="me@test.com", test_linkedin_url="https://www.linkedin.com/in/me")
    em = FakeEmail()
    with pytest.raises(LiveSendRefused):
        _go(store, run, s, live=True, em=em)
    assert em.sent == []


def test_unapproved_not_sent(store, settings_with_tests):
    run = _setup(store)
    for m in store.messages(run.id):
        m.approved = False
        store.update_message(m)
    _, em, li = _go(store, run, settings_with_tests)
    assert em.sent == [] and li.invites == []


@respx.mock
def test_unipile_invite_body_contains_note():
    s = Settings(_env_file=None, unipile_api_key="k", unipile_dsn="api1.unipile.com:13111", unipile_account_id="acc")
    respx.get("https://api1.unipile.com:13111/api/v1/users/me-test").mock(
        return_value=httpx.Response(200, json={"provider_id": "ACoXYZ", "is_relationship": False}))
    route = respx.post("https://api1.unipile.com:13111/api/v1/users/invite").mock(
        return_value=httpx.Response(201, json={"object": "UserInvitationSent", "invitation_id": "inv1"}))
    with httpx.Client() as c:
        u = UnipileSender(s, c)
        assert u.is_connected("https://www.linkedin.com/in/me-test/") is False
        assert u.invite("https://www.linkedin.com/in/me-test", "Hello there") == "inv1"
    import json
    body = json.loads(route.calls.last.request.content)
    assert body == {"provider_id": "ACoXYZ", "account_id": "acc", "message": "Hello there"}


@respx.mock
def test_unipile_dm_and_reply_check():
    s = Settings(_env_file=None, unipile_api_key="k", unipile_dsn="api1.unipile.com:13111", unipile_account_id="acc")
    respx.get("https://api1.unipile.com:13111/api/v1/users/me-test").mock(
        return_value=httpx.Response(200, json={"provider_id": "ACoXYZ", "is_relationship": True}))
    chat = respx.post("https://api1.unipile.com:13111/api/v1/chats").mock(
        return_value=httpx.Response(201, json={"object": "ChatStarted", "chat_id": "ch1", "message_id": "m1"}))
    respx.get("https://api1.unipile.com:13111/api/v1/chats/ch1/messages").mock(return_value=httpx.Response(200, json={
        "object": "MessageList", "items": [{"is_sender": 1, "timestamp": "2026-12-07T10:00:00.000Z"},
                                           {"is_sender": 0, "timestamp": "2026-12-08T09:00:00.000Z"}]}))
    with httpx.Client() as c:
        u = UnipileSender(s, c)
        assert u.send_dm("https://www.linkedin.com/in/me-test", "Hi") == "ch1"
        req = chat.calls.last.request
        assert req.headers["content-type"].startswith("multipart/form-data") and b"ACoXYZ" in req.content
        assert u.has_reply("ch1", NOW) is True
        assert u.has_reply("ch1", NOW + timedelta(days=2)) is False



def test_guessed_email_is_not_logged_as_the_recipient(store, settings_with_tests):
    run = _setup(store, email_status="pattern_mx")  # saved by an older version of the agent
    _go(store, run, settings_with_tests)
    m = next(m for m in store.messages(run.id) if m.id == "e0")
    assert m.real_recipient == "(no address found)"


def test_guessed_email_is_never_sent_to_live(store, settings_with_tests):
    run = _setup(store, email_status="pattern_mx")
    _, em, _ = _go(store, run, settings_with_tests, live=True)
    assert em.sent == [] and any(e.type == "no_address" for e in store.events("b0"))


def test_linkedin_sender_gets_a_web_client_when_none_is_passed(tmp_path):
    """The screen's Send button calls send_due without a client; LinkedIn must still be able to call Unipile."""
    from bdagent.send import default_senders
    from bdagent.settings import Settings

    s = Settings(_env_file=None, unipile_api_key="k", unipile_dsn="api1.unipile.com:1", unipile_account_id="a",
                 gmail_credentials_file=str(tmp_path / "none.json"), gmail_token_file=str(tmp_path / "none2.json"))
    sender = default_senders(s, None)["linkedin"]
    assert sender.client is not None and hasattr(sender.client, "get")



def test_safe_mode_sends_say_who_the_message_was_written_for(store, settings_with_tests):
    run = _setup(store)
    c = store.contacts("b0")[0]
    store.upsert_contact(c.model_copy(update={"title": "CEO"}))
    _, em, li = _go(store, run, settings_with_tests, li=FakeLinkedIn(connected=True))
    note = "Test send: written for Ravi Kumar, CEO, Biz0."
    assert em.sent[0][2] == note + "\n\nHello"
    assert li.dms[0][1] == note + "\n\nNote"
    m = next(m for m in store.messages(run.id) if m.id == "e0")
    assert m.body == "Hello"  # the stored message stays exactly as the business would get it


def test_safe_mode_invite_note_stays_within_linkedins_300_characters(store, settings_with_tests):
    run = _setup(store)
    m = next(m for m in store.messages(run.id) if m.id == "l0")
    store.update_message(m.model_copy(update={"body": "x" * 290}))
    _, _, li = _go(store, run, settings_with_tests)
    assert len(li.invites[0][1]) <= 300 and li.invites[0][1].startswith("Test send")


def test_live_sends_have_no_test_note(store, settings_with_tests, monkeypatch):
    from bdagent.send import with_test_note

    assert with_test_note("Hello", None, None, live=True) == "Hello"
