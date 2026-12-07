"""Stage 7: short, grounded first messages and follow-ups. Only checked facts go into the prompt."""
from __future__ import annotations

import re

from pydantic import BaseModel

from .db import new_id
from .models import Business, Contact, Evidence, Message, Run
from .parallel import run_parallel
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
- Sign emails with the sender's name and organisation given below. Never claim to be from any other company.
- why: one or two plain sentences for our own team saying why this business is a good fit to host the recording.
  No names of people. Anything marked as an estimate or as typical must be worded that way ("likely",
  "typically"), never as a checked fact about this business."""


class Drafts(BaseModel):
    email_subject: str
    email_body: str
    email_bump: str
    email_final: str
    linkedin_note: str
    linkedin_dm: str
    whatsapp_text: str
    why: str = ""


def _primary(contacts: list[Contact]) -> Contact | None:
    return next((c for c in contacts if c.role == "primary"), None)


def first_channel(b: Business, contacts: list[Contact], voice_note: bool) -> str:
    """Which way to reach out first, with the address or number to use and where it came from.

    Only details that were fetched are shown: an email printed on their website, a LinkedIn profile, the number on
    their Google Maps listing. A guessed email (older runs saved some as "pattern_mx") is never shown.
    """
    p = _primary(contacts)
    phone = (p and p.phone) or b.phone  # the contact's number is copied from the Google Maps listing
    if p and p.email and p.email_status == "found":
        ch = f"Email ({p.email}, from their website)"
    elif p and p.linkedin_url:
        ch = f"LinkedIn ({p.linkedin_url})"
    elif voice_note and phone:
        ch = f"WhatsApp ({phone}, from Google Maps)"
    elif phone:
        ch = f"Phone ({phone}, from Google Maps)"
    elif p and p.email and p.email_status == "generic":
        ch = f"Email ({p.email}, general inbox on their website)"
    else:
        return "None found on their website or Google Maps"
    place = f"{b.locality or ''} {b.address or ''}".lower()
    if b.priority == "Low" and any(h in place for h in HUBS):
        ch += " or walk-in"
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
    return body if OPT_OUT in body else f"{body}\n\n{OPT_OUT}"  # the writer may put it before the signature


def draft_for(b: Business, primary: Contact, facts: list[Evidence], profile: Profile, settings, llm) -> Drafts:
    checked = [f"- {e.field}: {e.value}" for e in facts if e.verified and e.field not in ("person", "email", "phone")]
    if b.worker_estimate and "default" in (b.worker_method or ""):
        workers = f"about {b.worker_estimate} hands-on workers (rough estimate for a typical shop of this type, not checked)"
    elif b.worker_estimate:
        workers = f"{b.worker_estimate} hands-on workers ({b.worker_method})"
    else:
        workers = "number of workers unknown"
    prompt = (f"Business: {b.name}, {b.sub_type or profile.industry}, {b.city}, {b.num_sites} site(s), {workers}.\n"
              f"Work we would film (typical for this type of business, not checked for this shop): "
              f"{', '.join(b.tasks[:3]) or 'their everyday repair work'}.\n"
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
        "why": " ".join(d.why.split())[:400],
    })


HEDGES = ("likely", "typically", "usually", "probably", "may ", "might", "could", "often", "about ", "around ",
          "estimated", "appears", "seems")


def checked_why(why: str, b: Business, contacts: list[Contact]) -> str:
    """Keep the AI's why sentence only if it follows the rules; otherwise use the plain reason from rank.
    Rules: no person's name, and any sentence about the profile's typical tasks, an estimated worker count or
    who the business employs must be hedged ("likely", "typically", ...)."""
    from .rank import plain_why

    text = " ".join(why.split())
    if not text:
        return plain_why(b, contacts)
    business_words = set(re.findall(r"\w+", b.name.lower()))
    for c in contacts:
        if any(len(w) > 2 and w not in business_words and re.search(rf"\b{re.escape(w)}\b", text.lower())
               for w in re.findall(r"\w+", c.name.lower())):
            return plain_why(b, contacts)
    estimated = b.worker_estimate and "default" in (b.worker_method or "")
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        s = sentence.lower()
        unchecked = (any(t.lower() in s for t in b.tasks) or re.search(r"\bemploy", s)
                     or (estimated and re.search(rf"(?<!\d){b.worker_estimate}(?!\d)", s)))
        if unchecked and not any(h in s + " " for h in HEDGES):
            return plain_why(b, contacts)
    return text


def draft_all(run: Run, profile: Profile, store, settings, llm, *, voice_note: bool = False, workers: int = 1) -> None:
    have = {m.business_id for m in store.messages(run.id)}
    todo = []
    for b in sorted((b for b in store.businesses(run.id) if b.rank), key=lambda b: b.rank):
        contacts = store.contacts(b.id)
        p = _primary(contacts)
        b.first_channel = first_channel(b, contacts, voice_note)
        store.upsert_business(b)
        if p and b.id not in have:
            todo.append((b, p))

    def one(item) -> None:
        b, p = item
        d = draft_for(b, p, store.evidence(b.id), profile, settings, llm)
        if d.why:  # the plain reason from rank is replaced by the sentence, if it passes the check
            b.why = checked_why(d.why, b, store.contacts(b.id))
            store.upsert_business(b)
        for channel, step, field in SCHEDULE:
            subject = None
            if channel == "email":
                subject = d.email_subject if step == 0 else f"Re: {d.email_subject}"
            store.add_message(Message(id=new_id(), contact_id=p.id, business_id=b.id, channel=channel, step=step,
                                      subject=subject, body=getattr(d, field)))

    run_parallel(one, todo, workers)
