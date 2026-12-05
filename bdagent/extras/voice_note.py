"""Extra A: a short AI voice note on WhatsApp, sent ONLY to TEST_PHONE (never --live).

The first sentence always says it is an AI voice note and who it is from; that sentence is built
here, not by the LLM. Only contacts confirmed by two sources get one, so a wrong name is never read aloud.
Sent through WaSender (unofficial WhatsApp gateway) from a separate test number; for real outreach use the
official WhatsApp Business API with an approved template (see COMPLIANCE.md).
"""
from __future__ import annotations

import asyncio
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import httpx

from ..db import new_id
from ..models import Event, Message
from ..safety import LiveSendRefused, resolve_recipient

VOICES = {"hi-IN": "hi-IN-SwaraNeural", "te-IN": "te-IN-ShrutiNeural", "en-IN": "en-IN-NeerjaNeural"}
CONSENT = {"hi-IN": "Workers ki recording sirf unki apni marzi se hogi.",
           "te-IN": "Workers ki recording sirf unki apni marzi se hogi.",
           "en-IN": "Workers are filmed only with their own consent."}
MAX_WORDS = 60
SEND_URL = "https://www.wasenderapi.com/api/send-message"
UPLOAD_URL = "https://wasenderapi.com/api/upload"

SYSTEM = ("You write the middle of a 20-second WhatsApp voice note to a small business owner in India. "
          "Simple spoken Hinglish (Roman script), warm and plain. Say: we film skilled hands-on work with a small "
          "camera on a cap for 1-2 days, the business is paid for the hours recorded, work continues as normal; "
          "ask if they have 10 minutes this week. Use only the facts given. Do not greet, do not introduce yourself, "
          "do not mention AI. At most 35 words.")


def _disclosure(first: str, lang: str, settings) -> str:
    if lang == "en-IN":
        return f"Hello {first}, this is an AI voice note from {settings.sender_name} at {settings.sender_org}."
    return f"Namaste {first} ji, yeh ek AI voice note hai {settings.sender_name} ki taraf se, {settings.sender_org} ke liye."


def voice_script(b, primary, facts, profile, settings, llm) -> str:
    lang = profile.voice_language.get(b.city, "hi-IN")
    first = primary.name.split()[0]
    head, tail = _disclosure(first, lang, settings), CONSENT.get(lang, CONSENT["en-IN"])
    checked = [f"{e.field}: {e.value}" for e in facts if e.verified and e.field not in ("person", "email", "phone")]
    prompt = (f"Business: {b.name} in {b.city}. Work we would film: {', '.join(b.tasks[:2]) or 'repair work'}.\n"
              f"Facts: {'; '.join(checked[:5]) or 'none'}")
    middle = " ".join(llm.text(SYSTEM, prompt).split())
    room = MAX_WORDS - len(head.split()) - len(tail.split())
    words = middle.split()[:max(room, 0)]
    middle = " ".join(words).rstrip(",;:")
    if middle and middle[-1] not in ".?!":
        middle += "."
    return " ".join(p for p in (head, middle, tail) if p)


async def synthesize(text: str, lang: str, out_mp3: Path) -> Path:
    import edge_tts

    await edge_tts.Communicate(text, VOICES.get(lang, VOICES["hi-IN"])).save(str(out_mp3))
    return out_mp3


def to_ogg_opus(mp3: Path, ogg: Path) -> Path:
    subprocess.run(["ffmpeg", "-y", "-i", str(mp3), "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", "32k",
                    str(ogg)], check=True, capture_output=True)
    return ogg


def make_audio(text: str, lang: str, ogg: Path) -> Path:
    mp3 = Path(ogg).with_suffix(".mp3")
    asyncio.run(synthesize(text, lang, mp3))
    return to_ogg_opus(mp3, Path(ogg))


def host_audio(path: Path, settings, client: httpx.Client) -> str:
    """Upload to WaSender's temporary media store (public for 24 hours)."""
    r = client.post(UPLOAD_URL, content=Path(path).read_bytes(), timeout=60,
                    headers={"Authorization": f"Bearer {settings.wasender_api_key}", "Content-Type": "audio/ogg"})
    r.raise_for_status()
    return r.json()["publicUrl"]


def send_voice_note(phone: str, audio_url: str, text: str | None, settings, client: httpx.Client) -> str:
    headers = {"Authorization": f"Bearer {settings.wasender_api_key}", "Content-Type": "application/json"}
    r = client.post(SEND_URL, json={"to": phone, "audioUrl": audio_url}, headers=headers, timeout=30)
    r.raise_for_status()
    msg_id = str(r.json().get("data", {}).get("msgId", ""))
    if text:
        client.post(SEND_URL, json={"to": phone, "text": text}, headers=headers, timeout=30).raise_for_status()
    return msg_id


def run_voice_notes(run, profile, store, settings, llm, client, *, live: bool, out_dir: Path | str = "output",
                    limit: int = 3, make_audio=make_audio, echo=lambda *a, **k: None) -> int:
    if live:
        raise LiveSendRefused("--voice-note only ever sends to TEST_PHONE; it refuses --live.")
    sent = 0
    done = {m.business_id for m in store.messages(run.id, channel="whatsapp_voice")}
    for b in sorted((b for b in store.businesses(run.id) if b.rank), key=lambda b: b.rank):
        if sent >= limit:
            break
        primary = next((c for c in store.contacts(b.id) if c.role == "primary"), None)
        real = (primary.phone if primary and primary.phone else None) or b.phone
        # Safe mode only (live is refused above): a name from 1 source is allowed, since the note goes to TEST_PHONE.
        if b.id in done or not primary or primary.confidence not in ("verified", "single_source") or not real:
            continue
        to = resolve_recipient("phone", real, settings, False)
        script = voice_script(b, primary, store.evidence(b.id), profile, settings, llm)
        folder = Path(out_dir) / run.id / "voice"
        folder.mkdir(parents=True, exist_ok=True)
        ogg = make_audio(script, profile.voice_language.get(b.city, "hi-IN"), folder / f"{b.id}.ogg")
        url = host_audio(ogg, settings, client)
        note = (f"{settings.sender_name}, {settings.sender_org}: 1-2 day paid recording of hands-on work at {b.name}. "
                "Reply here if interested, or reply STOP and we won't message again.")
        msg_id = send_voice_note(to, url, note, settings, client)
        now = datetime.now(timezone.utc)
        store.add_message(Message(id=new_id(), contact_id=primary.id, business_id=b.id, channel="whatsapp_voice",
                                  step=0, body=script, approved=True, sent_at=now, real_recipient=real,
                                  actual_recipient=to, external_id=msg_id))
        store.add_event(Event(business_id=b.id, type="voice_note", payload={"to": to, "file": str(ogg), "sources": len(primary.sources)}, at=now))
        echo(f"Voice note for {b.name} sent to {to}: {script}")
        sent += 1
    return sent
