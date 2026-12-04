from datetime import datetime, timezone

from bdagent.models import Business, Event, Message
from bdagent.stats import compute_stats


def _run(store):
    run = store.create_run("Repair", "Hyderabad")
    for k, v in {"places_calls": 100, "serper_calls": 1000, "llm_input_tokens": 1_000_000,
                 "llm_output_tokens": 100_000, "llm_provider": "claude", "seconds_discover": 120,
                 "seconds_enrich": 480}.items():
        store.set_counter(run.id, k, v)
    for i, status in enumerate(["verified", "verified", "needs_review", "rejected"]):
        store.upsert_business(Business(id=f"b{i}", run_id=run.id, name=f"B{i}", city="Hyderabad", status=status,
                                       rank=i + 1 if status == "verified" else None))
    now = datetime.now(timezone.utc)
    store.add_message(Message(id="m", business_id="b0", contact_id=None, channel="email", step=0, body="x", sent_at=now))
    store.add_event(Event(business_id="b0", type="reply", at=now))
    return store.get_run(run.id)


def test_cost_and_counts(store):
    st = compute_stats(_run(store), store, None)
    # 100*0.032 + 1000*0.001 + 1M*3/1M + 0.1M*15/1M = 3.2 + 1 + 3 + 1.5
    assert round(st["cost_usd"], 2) == 8.70
    assert st["run_minutes"] == 10.0
    assert (st["candidates"], st["verified"], st["needs_review"], st["rejected"], st["top50"]) == (4, 2, 1, 1, 2)
    assert st["sent_by_channel"] == {"email": 1} and st["replies"] == 1


def test_checks(store):
    st = compute_stats(_run(store), store, [(1, "Yes", "No"), (2, "Yes", "Yes – fixed title")])
    assert st["right_first_time"] == 1 and st["fixed"] == 1 and st["removed"] == 1


def test_removed_counts_rows_deleted_from_sheet(store):
    st = compute_stats(_run(store), store, [(1, "Yes", "No")])
    assert st["removed"] == 2  # 1 rejected + rank 2 deleted by the operator
