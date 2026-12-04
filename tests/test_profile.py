from bdagent.profile import DEFAULT_WEIGHTS, Profile, generate_profile, load_profile, save_profile, slugify, summarise_profile


def test_slugify():
    assert slugify("Repair and Servicing") == "repair-and-servicing"
    assert slugify("  Dental Labs & Clinics ") == "dental-labs-clinics"


def test_shipped_repair_profile_loads():
    p = load_profile("Repair and Servicing", "profiles")
    assert p is not None
    assert "mobile and laptop repair" in p.sub_types
    assert len(p.queries) >= 25
    assert "Hyderabad" in p.localities and "Delhi NCR" in p.localities
    assert all("{locality}" in q for q in p.queries)


def test_missing_profile_returns_none(tmp_path):
    assert load_profile("nothing here", str(tmp_path)) is None


def _sample(**kw):
    base = dict(
        industry="Dental Labs", slug="dental-labs", sub_types={"dental lab": 1.0},
        queries=["dental lab {locality}"], localities={"Pune": ["Kothrud"]},
        tasks={"dental lab": ["casting crowns"]}, decision_titles=["Owner"],
        positive_keywords=["CAD/CAM"], negative_keywords=["supplier"], angle="paid hours",
        voice_language={"Pune": "hi-IN"}, default_techs_per_site={"dental lab": 4},
    )
    base.update(kw)
    return base


def test_missing_weights_filled_with_defaults():
    p = Profile.model_validate(_sample())
    assert p.weights == DEFAULT_WEIGHTS
    p2 = Profile.model_validate(_sample(weights={"sites": 0.5}))
    assert p2.weights["sites"] == 0.5 and p2.weights["skill"] == DEFAULT_WEIGHTS["skill"]


def _draft():
    return {
        "sub_types": [{"name": "dental lab", "weight": 1.0}],
        "queries": ["dental lab {locality}", "no placeholder query"],
        "localities": [{"city": "Pune", "localities": ["Kothrud"]}],
        "tasks": [{"sub_type": "dental lab", "tasks": ["casting crowns"], "default_techs_per_site": 4}],
        "decision_titles": ["Owner"], "positive_keywords": ["CAD/CAM"], "negative_keywords": ["supplier"],
        "angle": "paid hours",
    }


def test_generate_and_save_roundtrip(tmp_path, fake_llm):
    llm = fake_llm({"ProfileDraft": _draft()})
    p = generate_profile("Dental Labs", ["Pune"], llm)
    assert p.queries == ["dental lab {locality}"]
    assert p.default_techs_per_site == {"dental lab": 4}
    path = save_profile(p, str(tmp_path))
    assert path.name == "dental-labs.yaml"
    assert load_profile("Dental Labs", str(tmp_path)) == p


def test_summary_mentions_key_parts():
    s = summarise_profile(Profile.model_validate(_sample()))
    assert "dental lab" in s and "Owner" in s and "Pune" in s
