"""`bdagent followup`: check for replies, stop sequences that should stop, send what is due.

Schedule (config followup_days): day 0 email + LinkedIn invite, day 2 CallFlow call (optional),
day 3 email bump, day 6 LinkedIn DM, day 10 last email. Any reply, bounce or opt-out stops a business.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from .models import Event
from .send import _aware, default_senders, send_due

STOP_TYPES = ("reply", "bounce", "optout", "linkedin_declined", "callflow_goal", "callflow_not_interested")


def should_stop(events: list[Event]) -> str | None:
    for e in events:
        if e.type in STOP_TYPES:
            return e.type
    return None


def _check_replies(run, store, senders, now, echo) -> None:
    known = {(e.message_id, e.type) for b in store.businesses(run.id) for e in store.events(b.id)}
    for m in store.messages(run.id):
        if not m.sent_at or not m.thread_id:
            continue
        sender = senders.get("email" if m.channel == "email" else "linkedin")
        try:
            if m.channel == "email" and sender:
                if sender.bounced(m.thread_id) and (m.id, "bounce") not in known:
                    store.add_event(Event(message_id=m.id, business_id=m.business_id, type="bounce", at=now))
                    if m.real_recipient:
                        store.suppress(m.real_recipient, "bounce")
                elif sender.replies_since(m.thread_id, _aware(m.sent_at)) and (m.id, "reply") not in known:
                    store.add_event(Event(message_id=m.id, business_id=m.business_id, type="reply",
                                          payload={"channel": "email"}, at=now))
            elif m.channel.startswith("linkedin") and sender and hasattr(sender, "has_reply"):
                if sender.has_reply(m.thread_id, _aware(m.sent_at)) and (m.id, "reply") not in known:
                    store.add_event(Event(message_id=m.id, business_id=m.business_id, type="reply",
                                          payload={"channel": "linkedin"}, at=now))
        except Exception as exc:  # noqa: BLE001 - a failed check must not block the rest
            echo(f"Reply check failed for message {m.id}: {exc}")


def _callflow(run, store, settings, client, now, live, echo) -> int:
    from .extras import callflow as cf

    if run.counters.get("handoff") != "callflow" or not cf.callflow_enabled(settings) or client is None:
        return 0
    pushed = 0
    msgs = store.messages(run.id)
    for m in (m for m in msgs if m.channel == "callflow_call" and m.external_id):
        if any(e.type.startswith("callflow_") for e in store.events(m.business_id)):
            continue
        data = cf.poll_result(m.external_id, settings, client)
        if data is not None:
            cf.handle_result(m.business_id, data, store)
    called = {m.business_id for m in msgs if m.channel == "callflow_call"}
    for b in store.businesses(run.id):
        if b.id in called or b.priority not in ("High", "Medium") or should_stop(store.events(b.id)):
            continue
        sent = [_aware(m.sent_at) for m in msgs if m.business_id == b.id and m.sent_at]
        if not sent or min(sent) + timedelta(days=2) > now:
            continue
        primary = next((c for c in store.contacts(b.id) if c.role == "primary"), None)
        try:
            lead = cf.push_lead(b, primary, settings, client, store=store, live=live)
            echo(f"CallFlow call queued for {b.name} (lead {lead}).")
            pushed += 1
        except Exception as exc:  # noqa: BLE001
            echo(f"CallFlow push failed for {b.name}: {exc}")
    return pushed


def run_followup(store, settings, config, *, live: bool, simulate_days: int = 0, now: datetime | None = None,
                 senders: dict | None = None, client=None, sleep=time.sleep, echo=lambda *a, **k: None,
                 run=None) -> dict[str, int]:
    run = run or store.latest_run()
    if run is None:
        return {"stopped": 0, "callflow_pushed": 0}
    real_now = _aware(now or datetime.now(timezone.utc))
    eff_now = real_now + timedelta(days=simulate_days)
    senders = senders if senders is not None else default_senders(settings, client)
    _check_replies(run, store, senders, real_now, echo)
    pushed = _callflow(run, store, settings, client, eff_now, live, echo)
    stopped = 0
    for b in store.businesses(run.id):
        reason = should_stop(store.events(b.id))
        if not reason:
            continue
        pending = [m for m in store.messages(run.id) if m.business_id == b.id and not m.sent_at and not m.cancelled]
        for m in pending:
            m.cancelled = True
            store.update_message(m)
        if pending:
            stopped += 1
            echo(f"Stopped {b.name}: {reason}.")
    counts = send_due(run, store, settings, config, live=live, now=eff_now, senders=senders, client=client,
                      sleep=sleep, echo=echo)
    return {**counts, "stopped": stopped, "callflow_pushed": pushed}
