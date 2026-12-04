import json
from pathlib import Path

import httpx
import pytest
import respx

from bdagent.extras import voice_note as vn
from bdagent.models import Business, Contact
from bdagent.profile import Profile
from bdagent.safety import LiveSendRefused
from bdagent.settings import Settings

DISCLOSURE = "Namaste Ravi ji, yeh ek AI voice note hai Asha ki taraf se, Acme ke liye."


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"m": 1.0}, queries=["q {locality}"],
                   localities={"Hyderabad": ["Ameerpet"]}, tasks={}, decision_titles=["Owner"], angle="Paid hours.",
                   voice_language={"Hyderabad": "hi-IN"})


def settings():
    return Settings(_env_file=None, sender_name="Asha", sender_org="Acme", wasender_api_key="wk",
                    test_email="me@test.com", test_linkedin_url="https://www.linkedin.com/in/me",
                    test_phone="+919999999999")


def biz():
    return Business(id="b1", run_id="r", name="Fixit", city="Hyderabad", phone="+919000000000", rank=1,
                    tasks=["replacing screens"])


def contact(conf="verified"):
    return Contact(id="c1", business_id="b1", role="primary", name="Ravi Kumar", confidence=conf)


def test_script_starts_with_disclosure_and_is_short(fake_llm):
    llm = fake_llm({"text": " ".join(["bahut"] * 100)})
    s = vn.voice_script(biz(), contact(), [], profile(), settings(), llm)
    assert s.startswith(DISCLOSURE)
    assert len(s.split()) <= 60
    assert vn.CONSENT["hi-IN"] in s


def test_ffmpeg_args(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(vn.subprocess, "run", lambda args, **kw: seen.setdefault("args", args))
    vn.to_ogg_opus(tmp_path / "in.mp3", tmp_path / "out.ogg")
    assert seen["args"] == ["ffmpeg", "-y", "-i", str(tmp_path / "in.mp3"), "-ac", "1", "-ar", "48000",
                            "-c:a", "libopus", "-b:a", "32k", str(tmp_path / "out.ogg")]


def _store(store):
    run = store.create_run("Repair", "Hyderabad")
    b = biz()
    b.run_id = run.id
    store.upsert_business(b)
    return run


def test_live_refused(store, fake_llm):
    run = _store(store)
    with pytest.raises(LiveSendRefused):
        vn.run_voice_notes(run, profile(), store, settings(), fake_llm({}), None, live=True)


@respx.mock
def test_sends_only_to_test_phone_and_only_verified(store, fake_llm, tmp_path):
    run = _store(store)
    store.upsert_contact(contact())
    up = respx.post("https://wasenderapi.com/api/upload").mock(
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
    assert up.calls.last.request.headers["content-type"] == "audio/ogg"
    bodies = [json.loads(cl.request.content) for cl in send.calls]
    assert bodies[0] == {"to": "+919999999999", "audioUrl": "https://wasenderapi.com/media/x.ogg"}
    assert all(b["to"] == "+919999999999" for b in bodies)
    assert len(bodies) == 2 and "STOP" in bodies[1]["text"]
    m = [m for m in store.messages(run.id) if m.channel == "whatsapp_voice"][0]
    assert m.real_recipient == "+919000000000" and m.actual_recipient == "+919999999999" and m.external_id == "7"
    assert (tmp_path / run.id / "voice" / "b1.ogg").exists()


def test_single_source_gets_no_voice_note(store, fake_llm, tmp_path):
    run = _store(store)
    store.upsert_contact(contact(conf="single_source"))
    n = vn.run_voice_notes(run, profile(), store, settings(), fake_llm({}), None, live=False, out_dir=tmp_path,
                           make_audio=lambda *a: pytest.fail("no audio"))
    assert n == 0
