import json
from pathlib import Path

from bdagent.profile import load_profile
from bdagent.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


def _env_names():
    return [n.upper() for n in Settings.model_fields]


def test_every_setting_in_env_example_and_readme():
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in _env_names():
        assert f"{name}=" in env, name
        assert name in readme, name


def test_readme_has_tiers_and_commands():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "| Tier |" in readme
    for cmd in ("bdagent doctor", "bdagent run", "bdagent followup", "bdagent stats", "--offline", "--live"):
        assert cmd in readme, cmd


def test_compliance_covers_channels():
    text = (ROOT / "COMPLIANCE.md").read_text(encoding="utf-8")
    for word in ("Email", "LinkedIn", "WhatsApp", "TRAI", "DPDP", "MCA", "suppression"):
        assert word in text, word


def test_second_profile_loads():
    p = load_profile("diagnostic labs", str(ROOT / "profiles"))
    assert p is not None and p.slug == "diagnostic-labs"
    assert all("{locality}" in q for q in p.queries) and len(p.queries) >= 15
    assert "Pune" in p.localities


def test_notebook_is_valid_json_with_tier0_run():
    nb = json.loads((ROOT / "notebooks" / "tier0_colab.ipynb").read_text(encoding="utf-8"))
    src = "".join("".join(c["source"]) for c in nb["cells"])
    assert "bdagent doctor" in src and "bdagent run" in src and "getpass" in src
