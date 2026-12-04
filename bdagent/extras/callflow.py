"""Extra B: a day-2 AI phone call through CallFlow's public /v1 API (no CallFlow code changes).

Use a separate demo workspace. In safe mode the call always goes to TEST_PHONE.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

import httpx

from ..db import new_id
from ..models import Business, Contact, Event, Message
from ..safety import resolve_recipient


def callflow_enabled(settings) -> bool:
    return bool(settings.callflow_api_key and settings.callflow_campaign_id)


def dnd_check(phone: str) -> Literal["unknown"]:
    """TRAI DND/NCPR lookup is not available through a public API, so this always says "unknown".
    Before any --live call, check the number on the operator's DLT portal (see COMPLIANCE.md)."""
    return "unknown"


def _headers(settings) -> dict:
    return {"Authorization": f"Bearer {settings.callflow_api_key}", "Content-Type": "application/json"}


def _base(settings) -> str:
    return settings.callflow_base_url.rstrip("/")


def push_lead(b: Business, primary: Contact | None, settings, client: httpx.Client, *, store,
              live: bool) -> str | None:
    """Queue the call. The number is ALWAYS TEST_PHONE (spec: AI calls never go to real businesses from here).
    Returns None if the business's number is suppressed."""
    real = (primary.phone if primary and primary.phone else None) or b.phone or ""
    if real and store.is_suppressed(real):
        return None
    to = resolve_recipient("phone", real, settings, False)
    body = {"lead": {"phone": to, "name": (primary.name if primary else b.name)[:200],
                     "fields": {"business": b.name, "sub_type": b.sub_type or "", "city": b.city,
                                "tasks": "; ".join(b.tasks[:3])}},
            "idempotencyKey": f"{b.id}-callflow-1"}
    r = client.post(f"{_base(settings)}/v1/campaigns/{settings.callflow_campaign_id}/leads", json=body,
                    headers=_headers(settings), timeout=30)
    r.raise_for_status()
    lead_id = r.json()["leadId"]
    store.add_message(Message(id=new_id(), contact_id=primary.id if primary else None, business_id=b.id,
                              channel="callflow_call", step=2, body="AI call via CallFlow", approved=True,
                              sent_at=datetime.now(timezone.utc), real_recipient=real or "(no phone)",
                              actual_recipient=to, external_id=lead_id))
    return lead_id


def poll_result(lead_id: str, settings, client: httpx.Client) -> dict | None:
    r = client.get(f"{_base(settings)}/v1/leads/{lead_id}/result", headers=_headers(settings), timeout=30)
    if r.status_code == 202:
        return None
    if r.status_code in (404, 410):
        return {"missing": True}
    r.raise_for_status()
    return r.json().get("data", {})


def _suppress_business(business_id: str, store, reason: str) -> None:
    try:
        b = store.business(business_id)
    except IndexError:
        return
    for v in [b.phone, *[x for c in store.contacts(business_id) for x in (c.email, c.phone, c.linkedin_url)]]:
        if v:
            store.suppress(v, reason)


def handle_result(business_id: str, data: dict, store) -> Event:
    if data.get("missing"):
        kind, payload = "callflow_missing", {}
    else:
        analysis = data.get("analysis") or {}
        payload = {"disposition": data.get("disposition"), **(analysis.get("extraction") or {})}
        if data.get("disposition") == "goal_achieved":
            kind = "callflow_goal"
        elif (analysis.get("evaluation") or {}).get("interested") is False:
            kind = "callflow_not_interested"
            _suppress_business(business_id, store, kind)
        else:
            kind = "callflow_done"
    e = Event(business_id=business_id, type=kind, payload=payload, at=datetime.now(timezone.utc))
    store.add_event(e)
    return e
