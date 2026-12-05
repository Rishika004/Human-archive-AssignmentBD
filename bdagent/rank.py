"""Stage 5: a transparent score. Every row keeps its breakdown so a person can see why it ranks where it does."""
from __future__ import annotations

import math

from .models import Business, Contact, Run
from .profile import Profile

WHY_SYSTEM = ("You write one or two short plain sentences saying why a business is a good fit to host a 1-2 day "
              "first-person video recording of its technicians at work. Use only the facts given. No hype, no names "
              "of people, no invented numbers. Anything marked as an estimate or as typical must be worded that way "
              "(\"likely\", \"typically\"), never as a checked fact about this business.")


def _primary(contacts: list[Contact]) -> Contact | None:
    return next((c for c in contacts if c.role == "primary"), contacts[0] if contacts else None)


def score(b: Business, contacts: list[Contact], profile: Profile) -> tuple[float, dict[str, float]]:
    sites = min(1.0, math.log2(b.num_sites + 1) / math.log2(21))
    text = " ".join([b.name, *b.tasks, *b.signals]).lower()
    skill = profile.sub_types.get(b.sub_type or "", 0.5)
    skill = min(1.0, skill + 0.1 * sum(k.lower() in text for k in profile.positive_keywords))
    size = min(1.0, math.log10(b.review_count + 1) / 3)
    if b.worker_estimate:
        size = 0.5 * size + 0.5 * min(1.0, b.worker_estimate / 50)

    p = _primary(contacts)
    top_titles = [t.lower() for t in profile.decision_titles[:3]]
    fast_yes = 0.0
    contactability = 0.0
    penalty = -0.1 * sum(k.lower() in text for k in profile.negative_keywords)
    if p:
        if p.confidence == "verified":
            fast_yes = 1.0 if any(t in (p.title or "").lower() for t in top_titles) else 0.6
        else:
            fast_yes = 0.3
            penalty -= 0.05
        if p.email_status in ("found", "pattern_mx"):
            contactability = 1.0
        elif p.linkedin_url:
            contactability = 0.7
        elif p.phone or b.phone:
            contactability = 0.4
        elif p.email_status == "generic":
            contactability = 0.2
    br = {"sites": round(sites, 3), "skill": round(skill, 3), "size": round(size, 3), "fast_yes": fast_yes,
          "contactability": contactability, "penalty": round(penalty, 3)}
    w = profile.weights
    total = sum(w.get(k, 0) * br[k] for k in ("sites", "skill", "size", "fast_yes", "contactability")) + penalty
    return round(total, 4), br


def assign_priority(ranked: list[Business], contacts_by_id: dict[str, list[Contact]]) -> None:
    for i, b in enumerate(ranked):
        p = _primary(contacts_by_id.get(b.id, []))
        verified = bool(p and p.confidence == "verified")
        if i < 15 and verified:
            b.priority = "High"
        elif i < 35:
            b.priority = "Medium"
        else:
            b.priority = "Low"


def _why(b: Business, facts: list[str], llm) -> str:
    est = "default" in (b.worker_method or "")
    workers = (f"about {b.worker_estimate} hands-on workers (rough estimate for a typical {b.sub_type or 'shop'}, "
               f"not checked)" if est else f"{b.worker_estimate} hands-on workers ({b.worker_method})")
    prompt = (f"Business: {b.name} ({b.sub_type}, {b.city}), {b.num_sites} site(s), {workers}.\n"
              f"Typical work for this type of business (not checked for this shop): "
              f"{', '.join(b.tasks[:3]) or 'unknown'}.\n"
              f"Score breakdown: {b.score_breakdown}.\nChecked facts:\n- " + "\n- ".join(facts[:8] or ["none"]))
    return " ".join(llm.text(WHY_SYSTEM, prompt).split())[:400]


def rank(run: Run, profile: Profile, store, llm, target: int = 50) -> list[Business]:
    pool = store.businesses(run.id)
    contacts = {b.id: store.contacts(b.id) for b in pool}
    for b in pool:
        b.score, b.score_breakdown = score(b, contacts[b.id], profile)
        b.rank, b.priority = None, None
    eligible = sorted((b for b in pool if b.status == "verified"), key=lambda b: -b.score)
    top = eligible[:target]
    assign_priority(top, contacts)
    for i, b in enumerate(top, 1):
        b.rank = i
        if not b.why:
            facts = [f"{e.field}: {e.value}" for e in store.evidence(b.id) if e.verified and e.field != "person"]
            b.why = _why(b, facts, llm)
    for b in pool:
        if "rank" not in b.stage_done:
            b.stage_done.append("rank")
        store.upsert_business(b)
    return top
