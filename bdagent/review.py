"""Stage 8: a person reads each business's first messages before anything is sent."""
from __future__ import annotations

from .draft import OPT_OUT


def set_approval(store, run_id: str, business_id: str, approved: bool, email_body: str | None = None) -> int:
    """Approve (or un-approve) every pending step for one business; optionally replace the first email's body."""
    group = [m for m in store.messages(run_id) if m.business_id == business_id and not m.cancelled and not m.sent_at]
    if email_body and email_body.strip():
        email0 = next((m for m in group if m.channel == "email" and m.step == 0), None)
        if email0:
            body = email_body.strip()
            email0.body = body if body.endswith(OPT_OUT) else f"{body}\n\n{OPT_OUT}"
    for m in group:
        m.approved = approved
        store.update_message(m)
    return len(group)


def review(run, store, auto_approve: bool, *, ask=input, echo=print) -> int:
    msgs = [m for m in store.messages(run.id) if not m.approved and not m.cancelled]
    by_biz: dict[str, list] = {}
    for m in msgs:
        by_biz.setdefault(m.business_id, []).append(m)
    names = {b.id: b for b in store.businesses(run.id)}
    approved = 0
    order = sorted(by_biz, key=lambda bid: names[bid].rank or 10**6)
    for bid in order:
        group = sorted(by_biz[bid], key=lambda m: (m.step, m.channel))
        if not auto_approve:
            b = names[bid]
            echo(f"\n#{b.rank} {b.name} ({b.city})")
            for m in group:
                if m.step == 0:
                    echo(f"--- {m.channel} ---")
                    if m.subject:
                        echo(f"Subject: {m.subject}")
                    echo(m.body)
            while True:
                choice = (ask("[a]pprove all steps / [e]dit email / [s]kip > ") or "").strip().lower()
                if choice == "e":
                    echo("Type the new email body; finish with an empty line.")
                    lines = []
                    while (line := ask("")) != "":
                        lines.append(line)
                    email0 = next((m for m in group if m.channel == "email" and m.step == 0), None)
                    if email0 and lines:
                        body = "\n".join(lines).rstrip()
                        email0.body = body if body.endswith(OPT_OUT) else f"{body}\n\n{OPT_OUT}"
                        store.update_message(email0)
                    continue
                break
            if choice != "a":
                continue
        approved += set_approval(store, run.id, bid, True)
    return approved
