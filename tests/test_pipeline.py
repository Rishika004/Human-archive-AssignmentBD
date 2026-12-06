import csv

import httpx
import pytest
import respx

from bdagent.pipeline import StageError, run_pipeline
from bdagent.profile import Profile, save_profile
from bdagent.settings import Config, Settings
from bdagent.sources.places import QuotaError

PAGE = ("<html><body><p>" + "Fixit Mobile Repair in Hyderabad does chip level soldering and screen work. " * 5
        + "</p><p>Ravi Kumar, Owner.</p></body></html>")


def _profile(tmp_path):
    p = Profile(industry="Gadget Repair", slug="gadget-repair", sub_types={"mobile and laptop repair": 1.0},
                queries=["mobile repair {locality}"], localities={"Hyderabad": ["Ameerpet", "Koti"]},
                tasks={"mobile and laptop repair": ["replacing phone screens"]},
                decision_titles=["Founder", "Owner"], angle="a", default_techs_per_site={"mobile and laptop repair": 4})
    save_profile(p, str(tmp_path / "profiles"))


def _place(i):
    return {"id": f"p{i}", "displayName": {"text": f"Fixit {i} Mobile Repair"}, "websiteUri": f"https://fixit{i}.in/",
            "googleMapsUri": f"https://maps.google.com/?cid={i}", "userRatingCount": 10 * i,
            "nationalPhoneNumber": f"090000000{i:02d}", "types": ["electronics_store"]}


def _llm_responses():
    def extracted(prompt):
        url = prompt.split("=== PAGE ")[1].split(" ===")[0]
        return {"facts": [{"field": "person", "value": "Ravi Kumar | Owner", "source_url": url, "quote": "Ravi Kumar, Owner"}]}
    drafts = {"email_subject": "Paid filming", "email_body": "Hi Ravi, short note.", "email_bump": "Nudge.",
              "email_final": "Last.", "linkedin_note": "Hi Ravi", "linkedin_dm": "Hi", "whatsapp_text": "Namaste"}
    return {"Extracted": extracted, "text": "Busy repair shop.", "Drafts": drafts}


def _settings(tmp_path):
    return Settings(_env_file=None, google_places_api_key="k", db_path=str(tmp_path / "t.db"))


def _mock_sites():
    for i in range(1, 4):
        respx.get(f"https://fixit{i}.in/").mock(return_value=httpx.Response(200, html=PAGE))
    respx.get("https://dns.google/resolve").mock(return_value=httpx.Response(200, json={"Status": 0}))


def _kw(tmp_path, fake_llm, search):
    return dict(profiles_dir=str(tmp_path / "profiles"), out_dir=str(tmp_path / "out"), llm=fake_llm(_llm_responses()),
                search=search, echo=lambda *a, **k: None)


@respx.mock
def test_end_to_end_writes_csv(tmp_path, fake_llm):
    _profile(tmp_path)
    _mock_sites()
    run = run_pipeline("Gadget Repair", "Hyderabad", 50, _settings(tmp_path), Config(),
                       **_kw(tmp_path, fake_llm, lambda q, k, c: [_place(1), _place(2), _place(3)]))
    rows = list(csv.reader(open(tmp_path / "out" / run.id / "top_50.csv", encoding="utf-8-sig")))
    assert rows[0][0] == "Rank" and len(rows) >= 2
    assert "Ravi Kumar" in rows[1][7]
    assert rows[1][11].startswith("Subject: Paid filming")


@respx.mock
def test_quota_error_names_resume_and_resume_skips_done(tmp_path, fake_llm):
    _profile(tmp_path)
    _mock_sites()
    settings = _settings(tmp_path)
    calls = {"n": 0}

    def flaky(q, k, c):
        calls["n"] += 1
        if calls["n"] == 2:
            raise QuotaError("Google Places quota exceeded (429)")
        return [_place(1), _place(2)]

    with pytest.raises(StageError) as ei:
        run_pipeline("Gadget Repair", "Hyderabad", 50, settings, Config(candidate_pool=10), **_kw(tmp_path, fake_llm, flaky))
    msg = str(ei.value)
    assert "discover" in msg and "bdagent run --resume" in msg
    run_id = msg.split("bdagent run --resume ")[1].split()[0]

    kw = _kw(tmp_path, fake_llm, lambda q, k, c: [_place(1), _place(2)])
    run = run_pipeline("Gadget Repair", "Hyderabad", 50, settings, Config(candidate_pool=10), resume=run_id, **kw)
    assert run.id == run_id
    first_llm_calls = len(kw["llm"].calls)
    kw2 = _kw(tmp_path, fake_llm, lambda q, k, c: pytest.fail("discover must not rerun"))
    run_pipeline("Gadget Repair", "Hyderabad", 50, settings, Config(candidate_pool=10), resume=run_id, **kw2)
    assert first_llm_calls > 0 and [c for c in kw2["llm"].calls if c[0] == "Extracted"] == []


def test_new_industry_without_yes_stops_after_profile(tmp_path, fake_llm):
    draft = {"sub_types": [{"name": "x lab", "weight": 0.9}], "queries": ["x lab {locality}"],
             "localities": [{"city": "Hyderabad", "localities": ["Ameerpet"]}],
             "tasks": [{"sub_type": "x lab", "tasks": ["t"], "default_techs_per_site": 3}],
             "decision_titles": ["Owner"], "positive_keywords": [], "negative_keywords": [], "angle": "a"}
    out = []
    run = run_pipeline("Brand New Thing", "Hyderabad", 50, _settings(tmp_path), Config(),
                       profiles_dir=str(tmp_path / "profiles"), out_dir=str(tmp_path / "out"),
                       llm=fake_llm({"ProfileDraft": draft}), search=lambda *a: pytest.fail("no search"),
                       echo=lambda *a, **k: out.append(" ".join(map(str, a))))
    assert run is None
    assert (tmp_path / "profiles" / "brand-new-thing.yaml").exists()
    assert any("--yes" in line for line in out)


@respx.mock
def test_offline_replay_needs_no_network_or_llm(tmp_path, fake_llm):
    _profile(tmp_path)
    _mock_sites()
    settings = _settings(tmp_path)
    kw = _kw(tmp_path, fake_llm, lambda q, k, c: [_place(1), _place(2), _place(3)])
    first = run_pipeline("Gadget Repair", "Hyderabad", 50, settings, Config(), **kw)
    respx.reset()
    kw2 = _kw(tmp_path, fake_llm, lambda *a: pytest.fail("no live search offline"))
    kw2["llm"] = fake_llm({})  # any uncached LLM call would KeyError
    again = run_pipeline("Gadget Repair", "Hyderabad", 50, settings, Config(), offline=True, **kw2)
    a = list(csv.reader(open(tmp_path / "out" / first.id / "top_50.csv", encoding="utf-8-sig")))
    b = list(csv.reader(open(tmp_path / "out" / again.id / "top_50.csv", encoding="utf-8-sig")))
    assert [r[1:10] for r in a] == [r[1:10] for r in b]


@respx.mock
def test_hunter_runs_after_ranking_with_the_configured_cap(tmp_path, fake_llm, monkeypatch):
    import bdagent.emails as emails

    seen = {}

    def fake_find(run, store, settings, client, *, max_lookups, offline=False, echo=None):
        seen["ranked"] = sum(1 for b in store.businesses(run.id) if b.rank)
        seen["cap"] = max_lookups
        return 0
    monkeypatch.setattr(emails, "find_emails", fake_find)
    _profile(tmp_path)
    _mock_sites()
    settings = Settings(_env_file=None, google_places_api_key="k", hunter_api_key="h", db_path=str(tmp_path / "t.db"))
    run_pipeline("Gadget Repair", "Hyderabad", 50, settings, Config(hunter_max_lookups=7),
                 **_kw(tmp_path, fake_llm, lambda q, k, c: [_place(1), _place(2), _place(3)]))
    assert seen["cap"] == 7 and seen["ranked"] >= 1
