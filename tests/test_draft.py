from bdagent.draft import OPT_OUT, Drafts, draft_all, draft_for, first_channel
from bdagent.models import Business, Contact, Evidence
from bdagent.profile import Profile
from bdagent.review import review
from bdagent.settings import Settings


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"m": 1.0}, queries=["q {locality}"],
                   localities={"Hyderabad": ["Ameerpet"]}, tasks={}, decision_titles=["Owner"], angle="Paid hours.")


def biz(**kw):
    return Business(id=kw.pop("id", "a"), run_id=kw.pop("run_id", "r"), name="Fixit", city="Hyderabad", **kw)


def contact(**kw):
    base = dict(id="c1", business_id="a", role="primary", name="Ravi Kumar", title="Owner", confidence="verified")
    base.update(kw)
    return Contact(**base)


DRAFT = {"email_subject": "Paid filming at Fixit", "email_body": "Hi Ravi,\nSee https://x.com for more.\nThanks",
         "email_bump": "Following up.", "email_final": "Last note.", "linkedin_note": ("word " * 80).strip(),
         "linkedin_dm": "Hi Ravi", "whatsapp_text": "Namaste"}


def test_first_channel_names_the_channel_and_where_the_detail_came_from():
    assert (first_channel(biz(), [contact(email="r@fixit.in", email_status="found")], False)
            == "Email (r@fixit.in, from their website)")
    assert (first_channel(biz(), [contact(linkedin_url="https://in.linkedin.com/in/r")], False)
            == "LinkedIn (https://in.linkedin.com/in/r)")
    assert first_channel(biz(phone="+91900"), [contact(phone="+91900")], True) == "WhatsApp (+91900, from Google Maps)"
    assert first_channel(biz(phone="+91900"), [contact(phone="+91900")], False) == "Phone (+91900, from Google Maps)"


def test_first_channel_never_shows_a_guessed_email():
    guessed = contact(email="r@fixit.in", email_status="pattern_mx")  # saved by an older version of the agent
    assert first_channel(biz(phone="+91900"), [guessed], False) == "Phone (+91900, from Google Maps)"
    assert "r@fixit.in" not in first_channel(biz(), [guessed], False)


def test_first_channel_falls_back_to_the_general_inbox_then_says_nothing_was_found():
    generic = contact(email="info@fixit.in", email_status="generic")
    assert first_channel(biz(), [generic], False) == "Email (info@fixit.in, general inbox on their website)"
    assert first_channel(biz(), [contact()], False) == "None found on their website or Google Maps"
    assert first_channel(biz(), [], False) == "None found on their website or Google Maps"


def test_first_channel_adds_walk_in_for_low_priority_market_shops():
    hub = biz(priority="Low", phone="+91900", address="Shop 4, Nehru Place, New Delhi")
    assert first_channel(hub, [contact()], False) == "Phone (+91900, from Google Maps) or walk-in"


def test_draft_for_trims_note_strips_links_adds_opt_out(fake_llm):
    llm = fake_llm({"Drafts": DRAFT})
    facts = [Evidence(field="service", value="screens", source_url="u", quote="q", verified=True),
             Evidence(field="service", value="INVENTED", source_url="u", quote="q", verified=False)]
    d = draft_for(biz(), contact(), facts, profile(), Settings(_env_file=None, sender_name="Asha", sender_org="Acme"), llm)
    assert isinstance(d, Drafts)
    assert len(d.linkedin_note) <= 300 and not d.linkedin_note.endswith(" ")
    assert "http" not in d.email_body
    assert d.email_body.rstrip().endswith(OPT_OUT)
    prompt = llm.calls[0][1]
    assert "screens" in prompt and "INVENTED" not in prompt and "Asha" in prompt and "Acme" in prompt


def _ranked(store):
    run = store.create_run("Repair", "Hyderabad")
    store.upsert_business(biz(run_id=run.id, rank=1, status="verified", priority="High"))
    store.upsert_business(biz(id="b", run_id=run.id, rank=2, status="verified"))  # no contact
    store.upsert_contact(contact(email="r@fixit.in", email_status="found"))
    return run


def test_draft_all_creates_five_messages_per_business_with_contact(store, fake_llm):
    run = _ranked(store)
    draft_all(run, profile(), store, Settings(_env_file=None), fake_llm({"Drafts": DRAFT}))
    msgs = store.messages(run.id)
    assert sorted((m.channel, m.step) for m in msgs) == [
        ("email", 0), ("email", 3), ("email", 10), ("linkedin_dm", 6), ("linkedin_invite", 0)]
    assert store.business("a").first_channel == "Email (r@fixit.in, from their website)"
    draft_all(run, profile(), store, Settings(_env_file=None), fake_llm({"Drafts": DRAFT}))
    assert len(store.messages(run.id)) == 5  # idempotent


def test_review_auto_approve(store, fake_llm):
    run = _ranked(store)
    draft_all(run, profile(), store, Settings(_env_file=None), fake_llm({"Drafts": DRAFT}))
    assert review(run, store, auto_approve=True) == 5
    assert all(m.approved for m in store.messages(run.id))


def test_review_interactive_skip_and_edit(store, fake_llm):
    run = _ranked(store)
    draft_all(run, profile(), store, Settings(_env_file=None), fake_llm({"Drafts": DRAFT}))
    answers = iter(["e", "New body line", "", "a"])
    n = review(run, store, auto_approve=False, ask=lambda _: next(answers), echo=lambda *a, **k: None)
    assert n == 5
    email0 = next(m for m in store.messages(run.id) if m.channel == "email" and m.step == 0)
    assert email0.body.startswith("New body line")


def test_review_skip_leaves_unapproved(store, fake_llm):
    run = _ranked(store)
    draft_all(run, profile(), store, Settings(_env_file=None), fake_llm({"Drafts": DRAFT}))
    assert review(run, store, auto_approve=False, ask=lambda _: "s", echo=lambda *a, **k: None) == 0


def test_opt_out_line_is_not_added_twice_when_it_sits_before_the_signature():
    from bdagent.draft import OPT_OUT, _with_opt_out

    body = f"Hi Pavan,\n\nCan we talk this week?\n{OPT_OUT}\n\nOutreach Team\nHuman Archive"
    assert _with_opt_out(body).count(OPT_OUT) == 1
    assert _with_opt_out("Hi Pavan,\n\nCan we talk?").endswith(OPT_OUT)
