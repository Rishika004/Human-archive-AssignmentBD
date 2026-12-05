from bdagent.models import Business, Contact
from bdagent.profile import Profile
from bdagent.rank import assign_priority, rank, score

KEYS = {"sites", "skill", "size", "fast_yes", "contactability", "penalty"}


def profile():
    return Profile(industry="Repair", slug="repair", sub_types={"mobile and laptop repair": 1.0, "laundry": 0.3},
                   queries=["q {locality}"], localities={"Hyderabad": ["Ameerpet"]},
                   tasks={"mobile and laptop repair": ["micro-soldering boards"]},
                   decision_titles=["Founder", "Owner", "Director", "Operations Manager"], angle="a",
                   positive_keywords=["soldering"], negative_keywords=["wholesale"])


def b(id, sites=1, reviews=50, status="verified", **kw):
    return Business(id=id, run_id="r", name=f"Biz {id}", city="Hyderabad", sub_type="mobile and laptop repair",
                    num_sites=sites, review_count=reviews, status=status, **kw)


def c(bid, conf="verified", title="Founder", email="found"):
    return Contact(id=f"c{bid}", business_id=bid, role="primary", name="X Y", title=title,
                   email="x@y.in" if email != "none" else None, email_status=email, confidence=conf)


def test_chain_with_verified_founder_beats_single_shop_single_source():
    p = profile()
    chain, _ = score(b("a", sites=10), [c("a")], p)
    shop, _ = score(b("b", sites=1), [c("b", conf="single_source", title="Owner")], p)
    assert chain > shop


def test_breakdown_keys_and_penalty():
    total, br = score(b("a", tasks=["micro-soldering boards"], signals=["wholesale too"]),
                      [c("a", conf="single_source")], profile())
    assert set(br) == KEYS
    assert br["penalty"] < 0
    assert br["skill"] > 1.0 * 0 and br["skill"] <= 1.0


def test_no_contact_scores_zero_fast_yes_and_contactability():
    _, br = score(b("a"), [], profile())
    assert br["fast_yes"] == 0 and br["contactability"] == 0


def test_phone_only_contactability():
    _, br = score(b("a", phone="+91900"), [c("a", email="none")], profile())
    assert br["contactability"] == 0.4


def test_assign_priority():
    ranked = [b(str(i)) for i in range(40)]
    cs = {x.id: [c(x.id)] for x in ranked}
    cs["3"] = [c("3", conf="single_source")]
    assign_priority(ranked, cs)
    assert ranked[0].priority == "High" and ranked[14].priority == "High"
    assert ranked[3].priority == "Medium"  # top 15 but no verified contact
    assert ranked[15].priority == "Medium" and ranked[34].priority == "Medium"
    assert ranked[35].priority == "Low"


def test_rank_excludes_needs_review_and_writes_plain_why(store, fake_llm):
    run = store.create_run("r", "Hyderabad")
    for x in [b("a", sites=5), b("b"), b("c", status="needs_review"), b("d", status="rejected")]:
        x.run_id = run.id
        store.upsert_business(x)
    store.upsert_contact(c("a"))
    store.upsert_contact(c("b", conf="single_source"))
    llm = fake_llm({"text": "Five branches doing board-level repair."})
    out = rank(run, profile(), store, llm, target=50)
    assert [x.id for x in out] == ["a", "b"]
    assert out[0].rank == 1 and out[0].why.startswith("5 sites")
    assert llm.calls == []  # the sentence is written later, in the same call as the drafts
    assert store.business("a").priority == "High" and store.business("b").priority == "Medium"
    assert store.business("c").rank is None
