from typer.testing import CliRunner

from bdagent.cli import app


def test_doctor_exits_zero(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["doctor"])
    assert r.exit_code == 0, r.output
    assert "Tier 0" in r.output


def test_run_refuses_live_without_confirmation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["run", "--industry", "x", "--city", "Hyderabad", "--send", "--live"], input="nope\n")
    assert r.exit_code != 0
    assert "SEND TO REAL BUSINESSES" in r.output


def test_stats_without_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = CliRunner().invoke(app, ["stats"])
    assert r.exit_code == 1 and "No runs yet" in r.output


def test_suppress_and_export(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from bdagent.db import Store

    r = CliRunner().invoke(app, ["suppress", "Owner@Shop.in"])
    assert r.exit_code == 0
    store = Store("bdagent.db")
    assert store.is_suppressed("owner@shop.in")
    run = store.create_run("Repair", "Hyderabad")
    store.cache_page("https://x.in/", "page")
    r = CliRunner().invoke(app, ["export", "--run", run.id, "--out", "samples/demo"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "samples/demo/top_50.csv").exists() and (tmp_path / "samples/demo/cache.json").exists()


def test_run_without_llm_key_or_bad_resume_gives_clear_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    r = CliRunner().invoke(app, ["run", "--industry", "Repair and Servicing", "--city", "Hyderabad"])
    assert r.exit_code == 1 and "bdagent doctor" in r.output and r.exception is None or isinstance(r.exception, SystemExit)
    r = CliRunner().invoke(app, ["run", "--resume", "nope"])
    assert r.exit_code == 1 and "No run" in r.output


def test_run_pool_option_overrides_candidate_pool(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}
    import bdagent.pipeline as pl

    def fake(industry, city, target, settings, config, **kw):
        seen["pool"] = config.candidate_pool
        return None
    monkeypatch.setattr(pl, "run_pipeline", fake)
    r = CliRunner().invoke(app, ["run", "--industry", "x", "--city", "Hyderabad", "--pool", "60"])
    assert r.exit_code == 0, r.output
    assert seen["pool"] == 60


def test_stats_says_cost_is_at_paid_rates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from bdagent.db import Store

    Store("bdagent.db").create_run("Repair", "Hyderabad")
    r = CliRunner().invoke(app, ["stats"])
    assert r.exit_code == 0, r.output
    assert "paid rates" in r.output and "free tier" in r.output.lower()
