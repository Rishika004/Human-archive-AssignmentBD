"""Stage 6: the deliverable. Google Sheet (5 tabs) plus CSV copies, from what is in the store."""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

TOP50_COLUMNS = ["Rank", "Company name + website", "Type of business", "City and number of sites",
                 "Approx. number of hands-on workers", "Hands-on work we could record", "Why this company",
                 "Person to contact", "Backup contact", "Source", "First channel", "Opening email / DM", "Priority",
                 "Checked by you", "Edited by hand"]
EVIDENCE_COLUMNS = ["Business", "Field", "Value", "Source URL", "Quote", "Verified"]
REVIEW_COLUMNS = ["Business", "Website or Maps", "City", "Reason", "Score"]
REJECTED_COLUMNS = ["Business", "Website or Maps", "City", "Reason"]
OUTREACH_COLUMNS = ["Business", "Channel", "Step", "Approved", "Real recipient", "Actually sent to", "Sent at",
                    "Subject", "Message"]
CHANNEL_LABEL = {"email": "Email", "linkedin_invite": "LinkedIn", "linkedin_dm": "LinkedIn",
                 "whatsapp_voice": "WhatsApp voice note", "whatsapp_text": "WhatsApp", "callflow_call": "AI call"}


def _person(c) -> str:
    if not c:
        return ""
    s = c.name + (f" — {c.title}" if c.title else "")
    return s + (" (1 source)" if c.confidence == "single_source" else "")


def _link(b) -> str:
    return b.website or b.maps_url or ""


def top50_rows(run, store) -> list[list[str]]:
    ranked = sorted((b for b in store.businesses(run.id) if b.rank), key=lambda b: b.rank)
    msgs: dict[str, list] = {}
    for m in store.messages(run.id):
        if not m.cancelled:
            msgs.setdefault(m.business_id, []).append(m)
    rows = []
    for b in ranked:
        cs = {c.role: c for c in store.contacts(b.id)}
        sources = [u for u in [b.maps_url, b.website] if u]
        for c in cs.values():
            sources += c.sources
        prefer = "linkedin_invite" if (b.first_channel or "").startswith("LinkedIn") else "email"
        first = sorted((m for m in msgs.get(b.id, []) if m.step == 0), key=lambda m: m.channel != prefer)
        opening = ""
        if first:
            m = first[0]
            opening = (f"Subject: {m.subject}\n\n" if m.subject else "") + m.body
        workers = f"{b.worker_estimate} ({b.worker_method})" if b.worker_estimate else ""
        rows.append([
            str(b.rank), f"{b.name} — {_link(b)}", b.sub_type or "",
            f"{b.city} · {b.num_sites} site{'s' if b.num_sites != 1 else ''}", workers, "; ".join(b.tasks[:3]),
            b.why or "", _person(cs.get("primary")), _person(cs.get("backup")),
            "\n".join(dict.fromkeys(sources)),
            b.first_channel or (CHANNEL_LABEL.get(first[0].channel, "") if first else ""), opening,
            b.priority or "", "No", "No"])
    return rows


def evidence_rows(run, store) -> list[list[str]]:
    rows = []
    for b in store.businesses(run.id):
        for e in store.evidence(b.id):
            rows.append([b.name, e.field, e.value, e.source_url, e.quote, "Yes" if e.verified else "No"])
    return rows


def review_rows(run, store) -> list[list[str]]:
    return [[b.name, _link(b), b.city, b.reject_reason or "", f"{b.score:.3f}"]
            for b in store.businesses(run.id, status="needs_review")]


def rejected_rows(run, store) -> list[list[str]]:
    return [[b.name, _link(b), b.city, b.reject_reason or ""] for b in store.businesses(run.id, status="rejected")]


def outreach_rows(run, store) -> list[list[str]]:
    names = {b.id: b.name for b in store.businesses(run.id)}
    return [[names.get(m.business_id, m.business_id), m.channel, str(m.step), "Yes" if m.approved else "No",
             m.real_recipient or "", m.actual_recipient or "", m.sent_at.isoformat() if m.sent_at else "",
             m.subject or "", m.body] for m in store.messages(run.id)]


def _tabs(run, store) -> list[tuple[str, list[str], list[list[str]]]]:
    return [("Top 50", TOP50_COLUMNS, top50_rows(run, store)),
            ("Evidence", EVIDENCE_COLUMNS, evidence_rows(run, store)),
            ("Needs review", REVIEW_COLUMNS, review_rows(run, store)),
            ("Rejected", REJECTED_COLUMNS, rejected_rows(run, store)),
            ("Outreach log", OUTREACH_COLUMNS, outreach_rows(run, store))]


def write_csv(run, store, out_dir: Path) -> Path:
    folder = Path(out_dir) / run.id
    folder.mkdir(parents=True, exist_ok=True)
    for name, header, rows in _tabs(run, store):
        with open(folder / (name.lower().replace(" ", "_") + ".csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
    return folder / "top_50.csv"


def _client(settings):
    import gspread

    return gspread.service_account(filename=settings.google_service_account_file or "service_account.json")


def publish_sheet(run, store, settings, *, gc=None) -> str:
    gc = gc or _client(settings)
    sheet_id = run.counters.get("sheet_id") or settings.google_sheet_id
    if sheet_id:
        sh = gc.open_by_key(sheet_id)
    else:
        sh = gc.create(f"BD Agent — {run.industry} — {run.city} — {date.today().isoformat()}")
    existing = {ws.title: ws for ws in sh.worksheets()}
    for i, (name, header, rows) in enumerate(_tabs(run, store)):
        values = [header] + rows
        if name in existing:
            ws = existing[name]
            ws.clear()
        elif i == 0:
            ws = sh.sheet1
            ws.update_title(name)
        else:
            ws = sh.add_worksheet(title=name, rows=max(len(values) + 5, 20), cols=len(header))
        ws.update(range_name="A1", values=values)
        ws.freeze(rows=1)
        ws.format("1:1", {"textFormat": {"bold": True}})
    if settings.sheet_share_email and not run.counters.get("sheet_id"):
        sh.share(settings.sheet_share_email, perm_type="user", role="writer", notify=False)
    store.set_counter(run.id, "sheet_id", sh.id)
    store.set_counter(run.id, "sheet_url", sh.url)
    return sh.url


def read_checks(sheet_url: str, settings, *, gc=None) -> list[tuple[int, str, str]]:
    gc = gc or _client(settings)
    values = gc.open_by_url(sheet_url).worksheet("Top 50").get_all_values()
    out = []
    for row in values[1:]:
        if row and row[0].strip().isdigit():
            row = row + [""] * (15 - len(row))
            out.append((int(row[0]), row[13].strip(), row[14].strip()))
    return out
