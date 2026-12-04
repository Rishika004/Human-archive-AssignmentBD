from unittest.mock import MagicMock

from bdagent.models import Business, Contact, Evidence, Message
from bdagent.settings import Settings
from bdagent.sheet import TOP50_COLUMNS, evidence_rows, publish_sheet, read_checks, top50_rows, write_csv

EXPECTED = ["Rank", "Company name + website", "Type of business", "City and number of sites",
            "Approx. number of hands-on workers", "Hands-on work we could record", "Why this company",
            "Person to contact", "Backup contact", "Source", "First channel", "Opening email / DM", "Priority",
            "Checked by you", "Edited by hand"]


def _run(store):
    run = store.create_run("Repair", "Hyderabad")
    store.upsert_business(Business(id="a", run_id=run.id, name="Fixit", website="https://fixit.in/", city="Hyderabad",
                                   sub_type="mobile and laptop repair", num_sites=3, worker_estimate=12,
                                   worker_method="3 sites × 4 techs (sub-type default)", tasks=["replacing screens"],
                                   why="Three branches.", rank=1, priority="High", status="verified",
                                   maps_url="https://maps.google.com/?cid=1"))
    store.upsert_business(Business(id="b", run_id=run.id, name="NoSite", city="Hyderabad", num_sites=1, rank=2,
                                   status="verified", maps_url="https://maps.google.com/?cid=2", priority="Medium"))
    store.upsert_business(Business(id="c", run_id=run.id, name="Later", city="Hyderabad", status="needs_review",
                                   reject_reason="no named decision-maker found"))
    store.upsert_contact(Contact(id="c1", business_id="a", role="primary", name="Ravi Kumar", title="Founder",
                                 confidence="verified", sources=["https://www.zaubacorp.com/x", "https://in.linkedin.com/in/r"]))
    store.upsert_contact(Contact(id="c2", business_id="b", role="primary", name="Sita Rao", title="Owner",
                                 confidence="single_source", sources=["https://nosite.in/"]))
    store.add_evidence("a", Evidence(field="team_size", value="12", source_url="https://fixit.in/about",
                                     quote="team of 12", verified=True))
    store.add_message(Message(id="m1", contact_id="c1", business_id="a", channel="email", step=0,
                              subject="Hi", body="Hello Ravi"))
    return run


def test_header_and_rows(store):
    run = _run(store)
    assert TOP50_COLUMNS == EXPECTED
    rows = top50_rows(run, store)
    assert len(rows) == 2
    a, b = rows
    assert a[0] == "1" and a[1] == "Fixit — https://fixit.in/"
    assert a[3] == "Hyderabad · 3 sites" and a[4].startswith("12 (")
    assert a[7] == "Ravi Kumar — Founder" and a[10] == "Email" and a[11].startswith("Subject: Hi")
    assert "https://www.zaubacorp.com/x" in a[9].split("\n")
    assert a[13] == "No" and a[14] == "No"
    assert b[1] == "NoSite — https://maps.google.com/?cid=2" and b[3] == "Hyderabad · 1 site"
    assert b[7] == "Sita Rao — Owner (1 source)"


def test_evidence_rows(store):
    run = _run(store)
    rows = evidence_rows(run, store)
    assert ["Fixit", "team_size", "12", "https://fixit.in/about", "team of 12", "Yes"] in rows


def test_write_csv(store, tmp_path):
    run = _run(store)
    path = write_csv(run, store, tmp_path)
    assert path.read_text(encoding="utf-8-sig").splitlines()[0].startswith("Rank,Company name + website")


def test_publish_sheet_creates_tabs_in_order(store):
    run = _run(store)
    gc = MagicMock()
    sh = gc.create.return_value
    sh.url = "https://docs.google.com/spreadsheets/d/X"
    sh.id = "X"
    sh.worksheets.return_value = [sh.sheet1]
    url = publish_sheet(run, store, Settings(_env_file=None, sheet_share_email="me@test.com"), gc=gc)
    assert url == sh.url
    sh.sheet1.update_title.assert_called_with("Top 50")
    added = [c.kwargs.get("title") or c.args[0] for c in sh.add_worksheet.call_args_list]
    assert added == ["Evidence", "Needs review", "Rejected", "Outreach log"]
    sh.share.assert_called_once()
    assert store.get_run(run.id).counters["sheet_id"] == "X"


def test_read_checks():
    gc = MagicMock()
    ws = gc.open_by_url.return_value.worksheet.return_value
    ws.get_all_values.return_value = [EXPECTED, ["1"] + [""] * 12 + ["Yes", "No"], ["2"] + [""] * 12 + ["Yes", "Yes"]]
    assert read_checks("https://x", Settings(_env_file=None), gc=gc) == [(1, "Yes", "No"), (2, "Yes", "Yes")]
