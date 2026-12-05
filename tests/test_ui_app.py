"""Task 3 of the UI plan: the Streamlit page (skipped when Streamlit is not installed)."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from bdagent.db import Store  # noqa: E402
from tests.test_ui_data import _seed  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "bdagent" / "ui" / "app.py")


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "ui.db"
    monkeypatch.setenv("BDAGENT_DB", str(path))
    for k in ("TEST_EMAIL", "TEST_LINKEDIN_URL", "TEST_PHONE"):
        monkeypatch.delenv(k, raising=False)
    return path


def _texts(at) -> str:
    parts = [e.value for kind in ("markdown", "caption", "info", "warning", "success", "error", "subheader")
             for e in getattr(at, kind)]
    return "\n".join(str(p) for p in parts)


def test_app_empty_db_says_no_runs(db):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert "No runs yet" in _texts(at)


def test_app_shows_rows_and_evidence_for_seeded_run(db):
    _seed(Store(str(db)))
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    table = at.dataframe[0].value
    assert list(table["Business"]) == ["Zed", "Fixit"]
    at.selectbox(key="evidence_for").select("Fixit").run()
    text = _texts(at)
    assert "Ravi Kumar, Owner" in text and "https://fixit.in/about" in text
    assert "name from 1 source" in text


def test_app_stopped_run_offers_resume(db):
    from bdagent.models import Business

    s = Store(str(db))
    run = s.create_run("Repair and Servicing", "Hyderabad")
    s.upsert_business(Business(id="q", run_id=run.id, name="Q", city="Hyderabad"))
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "No ranked rows yet" in _texts(at)
    assert any(b.key == "resume_results" for b in at.button)


def test_send_disabled_without_test_contacts(db):
    _seed(Store(str(db)))
    at = AppTest.from_file(APP, default_timeout=30).run()
    send = next(b for b in at.button if b.key == "send")
    assert send.disabled
    assert "TEST_EMAIL" in _texts(at)


def test_send_button_calls_send_due_in_safe_mode_only(db, monkeypatch):
    import bdagent.send as send_pkg

    seen = {}

    def fake_send_due(run, store, settings, config, **kw):
        seen.update(kw)
        return {"email": 1}

    monkeypatch.setattr(send_pkg, "send_due", fake_send_due)
    monkeypatch.setenv("TEST_EMAIL", "me@test.com")
    monkeypatch.setenv("TEST_LINKEDIN_URL", "https://www.linkedin.com/in/me")
    _seed(Store(str(db)))
    at = AppTest.from_file(APP, default_timeout=30).run()
    next(b for b in at.button if b.key == "send").click().run()
    assert not at.exception
    assert seen["live"] is False


def test_app_has_no_live_control(db):
    _seed(Store(str(db)))
    at = AppTest.from_file(APP, default_timeout=30).run()
    labels = [w.label for kind in ("button", "checkbox", "toggle", "radio") for w in getattr(at, kind)]
    assert labels and not any("live" in (lbl or "").lower() for lbl in labels)


def test_ui_command_without_streamlit_prints_install_hint(monkeypatch):
    import builtins

    from typer.testing import CliRunner

    from bdagent.cli import app

    real_import = builtins.__import__

    def no_streamlit(name, *a, **k):
        if name == "streamlit" or name.startswith("streamlit."):
            raise ImportError("no streamlit")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_streamlit)
    result = CliRunner().invoke(app, ["ui"])
    assert result.exit_code == 1
    assert 'pip install -e ".[ui]"' in result.output
