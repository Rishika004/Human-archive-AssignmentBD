from bdagent.doctor import doctor
from bdagent.settings import Settings


def test_tier0_ok_tier1_not(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rows = doctor(Settings(_env_file=None, google_places_api_key="k", anthropic_api_key="a"))
    tier0 = [r for r in rows if r[0] == "Tier 0" and r[1] in ("LLM", "Google Places")]
    assert tier0 and all(r[2] for r in tier0)
    gmail = next(r for r in rows if r[0] == "Tier 1" and r[1].startswith("Gmail"))
    assert not gmail[2] and "credentials.json" in gmail[3]


def test_missing_places_names_env_var_and_url(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rows = doctor(Settings(_env_file=None))
    places = next(r for r in rows if r[1] == "Google Places")
    assert not places[2] and "GOOGLE_PLACES_API_KEY" in places[3] and "console.cloud.google.com" in places[3]
