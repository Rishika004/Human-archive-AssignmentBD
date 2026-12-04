from bdagent.settings import Settings, load_config


def test_config_defaults(tmp_path):
    c = load_config(tmp_path / "missing.yaml")
    assert c.caps.invites_per_day == 15
    assert c.caps.email_per_day == 30
    assert c.caps.messages_per_day == 40
    assert c.followup_days == [0, 2, 3, 6, 10]
    assert c.verify_threshold == 90


def test_config_file_overrides(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("caps:\n  email_per_day: 10\n", encoding="utf-8")
    c = load_config(p)
    assert c.caps.email_per_day == 10
    assert c.caps.invites_per_day == 15


def test_settings_defaults():
    s = Settings(_env_file=None)
    assert s.callflow_base_url == "https://api.callflow.ai"
    assert s.db_path == "bdagent.db"
