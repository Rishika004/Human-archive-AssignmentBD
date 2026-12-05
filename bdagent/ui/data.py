"""What the screen shows, read from the store. No Streamlit here, so it is easy to test."""
from __future__ import annotations

import shutil

STAGES = ["discover", "enrich", "contacts", "verify", "rank", "draft"]


def _primary(store, business_id: str):
    cs = store.contacts(business_id)
    return next((c for c in cs if c.role == "primary"), cs[0] if cs else None)


def run_choices(store) -> list[tuple[str, str]]:
    out = []
    for r in sorted(store.runs(), key=lambda r: r.started_at, reverse=True):
        rows = sum(1 for b in store.businesses(r.id) if b.rank)
        out.append((r.id, f"{r.industry} · {r.city} · {rows} rows · {r.started_at:%Y-%m-%d %H:%M}"))
    return out


def result_rows(store, run_id: str) -> list[dict]:
    rows = []
    for b in sorted((b for b in store.businesses(run_id) if b.rank), key=lambda b: b.rank):
        p = _primary(store, b.id)
        rows.append({"rank": b.rank, "priority": b.priority, "business": b.name, "city": b.city, "type": b.sub_type,
                     "contact": p.name if p else None, "title": p.title if p else None,
                     "sources": len(p.sources) if p else 0, "why": b.why, "business_id": b.id})
    return rows


def evidence_rows(store, business_id: str) -> list[dict]:
    return [{"field": e.field, "value": e.value, "quote": e.quote, "source_url": e.source_url, "checked": e.verified}
            for e in store.evidence(business_id)]


def other_rows(store, run_id: str, status: str) -> list[dict]:
    return [{"business": b.name, "city": b.city, "reason": b.reject_reason or ""}
            for b in store.businesses(run_id, status)]


def outreach(store, run_id: str) -> list[dict]:
    msgs = store.messages(run_id)
    out = []
    for b in sorted((b for b in store.businesses(run_id) if b.rank), key=lambda b: b.rank):
        p = _primary(store, b.id)
        mine = [m for m in msgs if m.business_id == b.id]
        if not p or not mine:
            continue
        first = {m.channel: m for m in mine if m.step == 0}
        dm = next((m for m in mine if m.channel == "linkedin_dm"), None)
        email = first.get("email")
        out.append({"business_id": b.id, "business": b.name, "contact": p.name, "sources": len(p.sources),
                    "email_subject": email.subject if email else None, "email_body": email.body if email else None,
                    "linkedin_note": first["linkedin_invite"].body if "linkedin_invite" in first else None,
                    "linkedin_dm": dm.body if dm else None,
                    "approved": all(m.approved for m in mine if not m.cancelled),
                    "sent": any(m.sent_at for m in mine)})
    return out


def send_blockers(settings) -> list[str]:
    return [name for name, v in (("TEST_EMAIL", settings.test_email), ("TEST_LINKEDIN_URL", settings.test_linkedin_url))
            if not v]


def voice_blockers(settings) -> list[str]:
    missing = [name for name, v in (("TEST_PHONE", settings.test_phone), ("WASENDER_API_KEY", settings.wasender_api_key))
               if not v]
    if not shutil.which("ffmpeg"):
        missing.append("ffmpeg")
    return missing
