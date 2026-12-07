"""Sends approved messages that are due, within daily caps, to TEST_* contacts unless live."""
from __future__ import annotations

import random
import time
from datetime import datetime, timedelta, timezone

from ..models import Event
from ..safety import resolve_recipient

CAP_FIELD = {"email": "email_per_day", "linkedin_invite": "invites_per_day", "linkedin_dm": "messages_per_day"}


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


INVITE_LIMIT = 300  # LinkedIn's limit for a connection note


def with_test_note(body: str, contact, business, *, live: bool, limit: int | None = None) -> str:
    """In safe mode the message goes to a test contact but was written for someone else ("Hi Pavan"), so say who.
    The stored message is not changed: it stays exactly what the business would receive."""
    if live or contact is None or business is None:
        return body
    who = ", ".join(x for x in (contact.name, contact.title, business.name) if x)
    text = f"Test send: written for {who}.\n\n{body}"
    if limit and len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return text


def default_senders(settings, client) -> dict:
    from pathlib import Path

    out = {}
    if Path(settings.gmail_credentials_file).exists() or Path(settings.gmail_token_file).exists():
        from .gmail import GmailSender
        out["email"] = GmailSender(settings)
    if settings.unipile_api_key and settings.unipile_dsn and settings.unipile_account_id:
        import httpx

        from .unipile import UnipileSender
        out["linkedin"] = UnipileSender(settings, client or httpx.Client())  # the screen passes no client
    return out


def send_due(run, store, settings, config, *, live: bool, now: datetime | None = None, senders: dict | None = None,
             client=None, sleep=time.sleep, echo=lambda *a, **k: None) -> dict[str, int]:
    now = _aware(now or datetime.now(timezone.utc))
    if live:  # refuse up front, before anything leaves
        resolve_recipient("email", "check", settings, True)
    senders = senders if senders is not None else default_senders(settings, client)
    counts = {"email": 0, "linkedin_invite": 0, "linkedin_dm": 0, "capped": 0, "skipped": 0}
    msgs = store.messages(run.id)
    sent_today = {k: 0 for k in CAP_FIELD}
    for m in store.all_messages():  # caps are per sender account, across runs
        if m.sent_at and _aware(m.sent_at).date() == now.date() and m.channel in sent_today:
            sent_today[m.channel] += 1
    biz = {b.id: b for b in store.businesses(run.id)}
    by_biz: dict[str, list] = {}
    for m in msgs:
        by_biz.setdefault(m.business_id, []).append(m)
    order = sorted((m for m in msgs if m.channel in CAP_FIELD and m.approved and not m.cancelled and not m.sent_at),
                   key=lambda m: (biz[m.business_id].rank or 10**6, m.step, m.channel))
    first = True

    def event(m, type_, **payload):
        store.add_event(Event(message_id=m.id, business_id=m.business_id, type=type_, payload=payload, at=now))

    for m in order:
        sent = [x for x in by_biz[m.business_id] if x.sent_at]
        b = biz[m.business_id]
        if not sent and b.place_id and any(
                o.id != b.id and any(x.sent_at for x in store.business_messages(o.id))
                for o in store.businesses_by_place(b.place_id)):
            m.cancelled = True
            store.update_message(m)
            event(m, "already_contacted", place_id=b.place_id)
            counts["skipped"] += 1
            continue
        if any(bool(x.live) != live for x in sent if x.channel in CAP_FIELD):
            event(m, "mode_mismatch", live=live)
            counts["skipped"] += 1
            continue
        day0 = min((_aware(x.sent_at) for x in sent), default=now)
        if day0 + timedelta(days=m.step) > now:
            continue
        cap = getattr(config.caps, CAP_FIELD[m.channel])
        if sent_today[m.channel] >= cap:
            counts["capped"] += 1
            continue
        contact = next((c for c in store.contacts(m.business_id) if c.id == m.contact_id), None)
        kind = "email" if m.channel == "email" else "linkedin"
        if kind == "email":  # only an address printed on the business's own site; never a guessed one
            real = contact.email if contact and contact.email_status in ("found", "generic") else None
        else:
            real = contact.linkedin_url if contact else None
        if real and store.is_suppressed(real):
            m.cancelled = True
            store.update_message(m)
            event(m, "suppressed", recipient=real)
            counts["skipped"] += 1
            continue
        if live and not real:
            event(m, "no_address", channel=m.channel)
            counts["skipped"] += 1
            continue
        sender = senders.get(kind)
        if sender is None:
            counts["skipped"] += 1
            continue
        to = resolve_recipient(kind, real or "", settings, live)
        if not first:
            sleep(random.uniform(20, 90))
        first = False
        text = with_test_note(m.body, contact, b, live=live)
        try:
            if m.channel == "email":
                thread = next((x.thread_id for x in sent if x.channel == "email" and x.thread_id), None)
                m.external_id, m.thread_id = sender.send(to, m.subject or "", text, thread)
            elif m.channel == "linkedin_invite" and sender.is_connected(to):
                m.thread_id = m.external_id = sender.send_dm(to, text)
            elif m.channel == "linkedin_invite":
                m.external_id = sender.invite(to, with_test_note(m.body, contact, b, live=live, limit=INVITE_LIMIT))
            else:
                if not sender.is_connected(to):
                    event(m, "linkedin_not_connected")
                    counts["skipped"] += 1
                    continue
                m.thread_id = m.external_id = sender.send_dm(to, text)
        except Exception as exc:  # noqa: BLE001 - one failed send must not stop the rest
            event(m, "send_failed", error=str(exc)[:300])
            echo(f"Send failed for {biz[m.business_id].name} ({m.channel}): {exc}")
            counts["skipped"] += 1
            continue
        m.sent_at, m.real_recipient, m.actual_recipient, m.live = now, real or "(no address found)", to, live
        store.update_message(m)
        event(m, "sent", channel=m.channel, to=to)
        sent_today[m.channel] += 1
        counts[m.channel] += 1
    return counts
