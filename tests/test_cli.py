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
