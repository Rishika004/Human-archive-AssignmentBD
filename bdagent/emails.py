"""After ranking: look up personal emails for the top rows with Hunter, keeping only ones we see on the page.

Hunter credits are scarce (50 a month on the free plan), so only ranked rows whose contact has no personal email
are looked up, best rank first, up to `max_lookups`. An email is attached to a contact only when Hunter's
name matches the contact and the address is printed on one of the pages Hunter names (we fetch the page).
"""
from __future__ import annotations

from .contacts import norm_name
from .discover import domain_of
from .models import Evidence, Run
from .sources.hunter import HunterLimit, hunter_emails
from .sources.web import fetch_page


def _same_person(contact_name: str, first: str, last: str) -> bool:
    words = norm_name(contact_name).split()
    f, l = norm_name(first), norm_name(last)
    if not words or not f or words[0] != f:
        return False
    return not l or l == words[-1] or len(words) == 1


def find_emails(run: Run, store, settings, client, *, max_lookups: int = 15, offline: bool = False,
                echo=lambda *a, **k: None) -> int:
    """Returns how many contacts got an email. Never raises for Hunter trouble: it just stops looking."""
    if not settings.hunter_api_key and not offline:
        return 0
    ranked = sorted((b for b in store.businesses(run.id) if b.rank and b.website), key=lambda b: b.rank)
    added = lookups = 0
    for b in ranked:
        contacts = [c for c in store.contacts(b.id) if c.email_status != "found"]
        domain = domain_of(b.website)
        if not contacts or not domain:
            continue
        if lookups >= max_lookups:
            break
        lookups += 1
        try:
            found = hunter_emails(domain, settings.hunter_api_key, client, store, offline=offline, run_id=run.id)
        except HunterLimit as exc:
            echo(f"Hunter: {exc}. Skipping the rest.")
            break
        for c in contacts:
            for e in found:
                if not _same_person(c.name, e["first_name"], e["last_name"]):
                    continue
                page = next((u for u in e["sources"]
                             if e["email"] in fetch_page(u, store, client, offline=offline, run_id=run.id).lower()),
                            None)
                if not page:
                    continue
                store.add_evidence(b.id, Evidence(field="email", value=e["email"], source_url=page, quote=e["email"],
                                                  verified=True))
                c.email, c.email_status = e["email"], "found"
                store.upsert_contact(c)
                added += 1
                break
    return added
