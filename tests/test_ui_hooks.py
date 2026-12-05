"""Task 1 of the UI plan: stage callback, set_approval, voice note allows 1-source names in safe mode."""
import json
from pathlib import Path

import httpx
import pytest
import respx

from bdagent.models import Message
from bdagent.pipeline import StageError, run_pipeline
from bdagent.settings import Config
from bdagent.sources.places import QuotaError
from tests.test_pipeline import _kw, _mock_sites, _place, _profile, _settings


@respx.mock
def test_on_stage_reports_each_stage_in_order(tmp_path, fake_llm):
    _profile(tmp_path)
    _mock_sites()
    seen = []
    run_pipeline("Gadget Repair", "Hyderabad", 50, _settings(tmp_path), Config(),
                 on_stage=lambda name, status, info: seen.append((name, status, info)),
                 **_kw(tmp_path, fake_llm, lambda q, k, c: [_place(1), _place(2), _place(3)]))
    done = [n for n, s, _ in seen if s == "done"]
    assert done == ["discover", "enrich", "contacts", "verify", "rank", "draft"]
    assert all(isinstance(i["seconds"], float) for _, s, i in seen if s == "done")
    assert [n for n, s, _ in seen if s == "start"] == done


@respx.mock
def test_on_stage_reports_error_with_message(tmp_path, fake_llm):
    _profile(tmp_path)
    seen = []

    def boom(q, k, c):
        raise QuotaError("Google Places quota exceeded (429)")

    with pytest.raises(StageError):
        run_pipeline("Gadget Repair", "Hyderabad", 50, _settings(tmp_path), Config(),
                     on_stage=lambda name, status, info: seen.append((name, status, info)),
                     **_kw(tmp_path, fake_llm, boom))
    assert ("discover", "error") in [(n, s) for n, s, _ in seen]
    assert "quota" in next(i for n, s, i in seen if s == "error")["message"].lower()


def _messages(store):
    from bdagent.models import Business

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b", run_id=run.id, name="Fixit", city="Hyderabad", rank=1))
    for ch, step in (("email", 0), ("linkedin_invite", 0), ("email", 3)):
        store.add_message(Message(id=f"{ch}{step}", contact_id="c", business_id="b", channel=ch, step=step,
                                  subject="s" if ch == "email" else None, body="old body"))
    return run


def test_set_approval_approves_all_steps_and_edits_email(store):
    from bdagent.draft import OPT_OUT
    from bdagent.review import set_approval

    run = _messages(store)
    assert set_approval(store, run.id, "b", True, email_body="Hi Ravi, new text.") == 3
    ms = {m.id: m for m in store.messages(run.id)}
    assert all(m.approved for m in ms.values())
    assert ms["email0"].body.startswith("Hi Ravi, new text.") and ms["email0"].body.rstrip().endswith(OPT_OUT)
    assert ms["email3"].body == "old body"


def test_set_approval_false_leaves_messages_unapproved(store):
    from bdagent.review import set_approval

    run = _messages(store)
    set_approval(store, run.id, "b", False)
    assert not any(m.approved for m in store.messages(run.id))


@respx.mock
def test_voice_note_allows_one_source_name_in_safe_mode(store, fake_llm, tmp_path):
    from bdagent.extras import voice_note as vn
    from tests.test_voice_note import _store, contact, profile, settings

    run = _store(store)
    store.upsert_contact(contact(conf="single_source").model_copy(update={"sources": ["https://shop.in/about"]}))
    respx.post("https://wasenderapi.com/api/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "publicUrl": "https://wasenderapi.com/media/x.ogg"}))
    send = respx.post("https://www.wasenderapi.com/api/send-message").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {"msgId": 7}}))

    def fake_audio(text, lang, ogg):
        Path(ogg).write_bytes(b"OggS fake")
        return Path(ogg)

    with httpx.Client() as c:
        n = vn.run_voice_notes(run, profile(), store, settings(), fake_llm({"text": "Aapke kaam ki baat."}), c,
                               live=False, out_dir=tmp_path, make_audio=fake_audio)
    assert n == 1
    assert all(json.loads(cl.request.content)["to"] == "+919999999999" for cl in send.calls)
    ev = [e for e in store.events("b1") if e.type == "voice_note"][0]
    assert ev.payload["sources"] == 1


def test_voice_note_still_refuses_live(store, fake_llm):
    from bdagent.extras import voice_note as vn
    from bdagent.safety import LiveSendRefused
    from tests.test_voice_note import _store, profile, settings

    run = _store(store)
    with pytest.raises(LiveSendRefused):
        vn.run_voice_notes(run, profile(), store, settings(), fake_llm({}), None, live=True)
