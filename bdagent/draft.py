"""Stage 7: short, grounded first messages and follow-ups. Only checked facts go into the prompt."""
from __future__ import annotations

import re

from pydantic import BaseModel

from .db import new_id
from .models import Business, Contact, Evidence, Message, Run
from .profile import Profile

OPT_OUT = "If this isn't relevant, reply 'no' and I won't write again."
HUBS = ("nehru place", "gaffar market", "lajpat rai market", "chenoy trade centre", "ctc", "koti", "abids")
SCHEDULE = [("email", 0, "email_body"), ("linkedin_invite", 0, "linkedin_note"), ("email", 3, "email_bump"),
            ("linkedin_dm", 6, "linkedin_dm"), ("email", 10, "email_final")]

SYSTEM = f"""You write cold outreach for a company that films skilled hands-on work (first-person video, a small
camera on a cap) to train AI and robots. The business is paid for the hours recorded; technicians keep working as normal;
it takes 1-2 days. Write like a polite, busy person in India: plain words, no hype, no emojis, no flattery.
Rules:
- Use ONLY the facts provided. Never invent numbers, names, clients or claims.
- email_body: at most 5 short lines, plain text, no links, greet the person by first name, mention one concrete
  hands-on task they do, ask for a 10-minute call. End with exactly: "{OPT_OUT}"
- email_bump (day 3): 2 lines, polite nudge. email_final (day 10): 2 lines, last note, easy to say no.
- linkedin_note: under 300 characters. linkedin_dm (after connecting): 3 short lines.
- whatsapp_text: 2 short lines in simple Hinglish.
- Sign emails with the sender's name and organisation given below. Never claim to be from any other company."""


class Drafts(BaseModel):
    email_subject: str
    email_body: str
    email_bump: str
    email_final: str
    linkedin_note: str
    linkedin_dm: str
    whatsapp_text: str


def _primary(contacts: list[Contact]) -> Contact | None:
    return next((c for c in contacts if c.role == "primary"), None)


def first_channel(b: Business, contacts: list[Contact], voice_note: bool) -> str:
    p = _primary(contacts)
    if p and p.email_status in ("found", "pattern_mx"):
        ch = "Email"
    elif p and p.linkedin_url:
        ch = "LinkedIn"
    elif voice_note and (b.phone or (p and p.phone)):
        ch = "WhatsApp"
    else:
        ch = "Phone"
    place = f"{b.locality or ''} {b.address or ''}".lower()
    if b.priority == "Low" and any(h in place for h in HUBS):
        ch += " (or walk-in)"
    return ch


def _trim(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit + 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:-")[:limit]


def _no_links(text: str) -> str:
    text = re.sub(r"\S*(https?://|www\.)\S*", "", text)
    return "\n".join(" ".join(line.split()) for line in text.splitlines())


def _with_opt_out(body: str) -> str:
    body = body.rstrip()
    return body if body.endswith(OPT_OUT) else f"{body}\n\n{OPT_OUT}"


def draft_for(b: Business, primary: Contact, facts: list[Evidence], profile: Profile, settings, llm) -> Drafts:
    checked = [f"- {e.field}: {e.value}" for e in facts if e.verified and e.field not in ("person", "email", "phone")]
    prompt = (f"Business: {b.name}, {b.sub_type or profile.industry}, {b.city}, {b.num_sites} site(s).\n"
              f"Work we would film: {', '.join(b.tasks[:3]) or 'their everyday repair work'}.\n"
              f"Person: {primary.name} ({primary.title or 'decision-maker'}).\n"
              f"Why they might say yes: {profile.angle}\n"
              f"Checked facts:\n" + ("\n".join(checked[:10]) or "- none beyond the listing") + "\n"
              f"Sender: {settings.sender_name}, {settings.sender_org}.")
    d = llm.json(SYSTEM, prompt, Drafts)
    return d.model_copy(update={
        "email_subject": _trim(_no_links(d.email_subject), 80),
        "email_body": _with_opt_out(_no_links(d.email_body)),
        "email_bump": _no_links(d.email_bump),
        "email_final": _no_links(d.email_final),
        "linkedin_note": _trim(_no_links(d.linkedin_note), 300),
        "linkedin_dm": _no_links(d.linkedin_dm),
    })


def draft_all(run: Run, profile: Profile, store, settings, llm, *, voice_note: bool = False) -> None:
    have = {m.business_id for m in store.messages(run.id)}
    for b in sorted((b for b in store.businesses(run.id) if b.rank), key=lambda b: b.rank):
        contacts = store.contacts(b.id)
        p = _primary(contacts)
        b.first_channel = first_channel(b, contacts, voice_note)
        store.upsert_business(b)
        if not p or b.id in have:
            continue
        d = draft_for(b, p, store.evidence(b.id), profile, settings, llm)
        for channel, step, field in SCHEDULE:
            subject = None
            if channel == "email":
                subject = d.email_subject if step == 0 else f"Re: {d.email_subject}"
            store.add_message(Message(id=new_id(), contact_id=p.id, business_id=b.id, channel=channel, step=step,
                                      subject=subject, body=getattr(d, field)))
