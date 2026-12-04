import json

import httpx
import respx

from bdagent.extras.callflow import callflow_enabled, dnd_check, handle_result, poll_result, push_lead
from bdagent.models import Business, Contact
from bdagent.settings import Settings

BASE = "https://cf.test"


def s(**kw):
    return Settings(_env_file=None, callflow_api_key="ck", callflow_base_url=BASE, callflow_campaign_id="cmp1",
                    test_email="me@test.com", test_linkedin_url="https://www.linkedin.com/in/me",
                    test_phone="+919999999999", **kw)


def biz(store, run):
    b = Business(id="b1", run_id=run.id, name="Fixit", city="Hyderabad", phone="+919000000000",
                 sub_type="mobile and laptop repair", tasks=["replacing screens", "soldering"])
    store.upsert_business(b)
    return b


@respx.mock
def test_push_uses_test_phone_and_idempotency_key(store):
    run = store.create_run("r", "Hyderabad")
    b = biz(store, run)
    p = Contact(id="c1", business_id="b1", role="primary", name="Ravi Kumar", phone="+919000000000")
    route = respx.post(f"{BASE}/v1/campaigns/cmp1/leads").mock(return_value=httpx.Response(
        202, json={"leadId": "L1", "status": "queued", "deduplicated": False}))
    with httpx.Client() as c:
        lead = push_lead(b, p, s(), c, store=store, live=False)
    assert lead == "L1"
    body = json.loads(route.calls.last.request.content)
    assert body["lead"]["phone"] == "+919999999999" and body["idempotencyKey"] == "b1-callflow-1"
    assert body["lead"]["name"] == "Ravi Kumar" and body["lead"]["fields"]["tasks"] == "replacing screens; soldering"
    assert all(isinstance(v, str) for v in body["lead"]["fields"].values())
    assert route.calls.last.request.headers["authorization"] == "Bearer ck"
    m = [m for m in store.messages(run.id) if m.channel == "callflow_call"][0]
    assert m.external_id == "L1" and m.actual_recipient == "+919999999999" and m.real_recipient == "+919000000000"


@respx.mock
def test_poll_pending_and_done(store):
    respx.get(f"{BASE}/v1/leads/L1/result").mock(return_value=httpx.Response(202, json={"status": "pending"}))
    respx.get(f"{BASE}/v1/leads/L2/result").mock(return_value=httpx.Response(200, json={"data": {
        "status": "completed", "disposition": "goal_achieved",
        "analysis": {"status": "DONE", "evaluation": {}, "extraction": {"callback_time": "Tue 4pm"}}}}))
    respx.get(f"{BASE}/v1/leads/L3/result").mock(return_value=httpx.Response(410, json={}))
    with httpx.Client() as c:
        assert poll_result("L1", s(), c) is None
        data = poll_result("L2", s(), c)
        assert data["disposition"] == "goal_achieved"
        assert poll_result("L3", s(), c) == {"missing": True}


def test_handle_result_events(store):
    run = store.create_run("r", "Hyderabad")
    biz(store, run)
    assert handle_result("b1", {"disposition": "goal_achieved", "analysis": {"evaluation": {}, "extraction": {
        "callback_time": "Tue 4pm"}}}, store).type == "callflow_goal"
    assert handle_result("b1", {"disposition": "completed", "analysis": {"evaluation": {"interested": False},
                                                                          "extraction": {}}}, store).type == "callflow_not_interested"
    assert handle_result("b1", {"disposition": "no_answer", "analysis": {"evaluation": {}, "extraction": {}}},
                         store).type == "callflow_done"
    assert handle_result("b1", {"missing": True}, store).type == "callflow_missing"
    ev = store.events("b1")
    assert ev[0].payload["callback_time"] == "Tue 4pm"


def test_disabled_without_keys():
    assert callflow_enabled(Settings(_env_file=None)) is False
    assert callflow_enabled(s()) is True
    assert dnd_check("+919000000000") == "unknown"
