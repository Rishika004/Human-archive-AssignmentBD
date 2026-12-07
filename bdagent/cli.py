"""Command line: bdagent doctor | run | profile | followup | stats | ui."""
from __future__ import annotations

import sys

import typer
from rich.console import Console
from rich.table import Table

from .doctor import doctor as doctor_rows
from .settings import Settings, load_config

for _stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    if hasattr(_stream, "reconfigure") and (_stream.encoding or "").lower() != "utf-8":
        _stream.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(add_completion=False, help="Find, check and rank real businesses, then reach out (safe mode by default).")
console = Console()


def _settings() -> Settings:
    return Settings()


@app.command()
def doctor() -> None:
    """Show which features work with the keys you have, and how to fix the rest."""
    t = Table(title="bdagent doctor")
    for col in ("Tier", "Capability", "OK", "How to fix"):
        t.add_column(col, overflow="fold")
    for tier, cap, ok, fix in doctor_rows(_settings()):
        t.add_row(tier, cap, "[green]yes[/]" if ok else "[red]no[/]", "" if ok else fix)
    console.print(t)
    console.print("Tier 0 (LLM + Google Places) is all you need for the ranked, checked list.")


@app.command()
def run(
    industry: str = typer.Option(None, help='e.g. "Repair and Servicing"'),
    city: str = typer.Option(None, help='One city or a comma list: "Delhi NCR,Hyderabad"'),
    target: int = typer.Option(50, help="Rows in the final list"),
    pool: int = typer.Option(None, help="Candidates to search (default from config.yaml: 200). "
                                         "About 10 candidates per final row in small-shop industries."),
    resume: str = typer.Option(None, help="Run id to continue"),
    offline: bool = typer.Option(False, help="Replay from cache only: no network, no keys"),
    cache_file: str = typer.Option(None, help="Load a cache.json (e.g. from samples/) before an offline replay"),
    yes: bool = typer.Option(False, "--yes", help="Accept a newly generated industry profile and keep going"),
    send: bool = typer.Option(False, help="Send approved first messages (to TEST_* contacts unless --live)"),
    live: bool = typer.Option(False, help="Send to real businesses (needs typed confirmation)"),
    voice_note: bool = typer.Option(False, help="Extra A: AI voice note on WhatsApp to TEST_PHONE only"),
    handoff: str = typer.Option(None, help="Extra B: 'callflow' for a day-2 AI call"),
    auto_approve: bool = typer.Option(False, help="Approve all drafts without the review screen"),
) -> None:
    """Run the pipeline: discover → enrich → contacts → verify → rank → sheet (→ draft → send)."""
    from .llm import ConfigError
    from .pipeline import StageError, run_pipeline
    from .safety import LIVE_CONFIRMATION, LiveSendRefused, check_live_allowed

    settings = _settings()
    if not resume and not (industry and city):
        console.print("[red]Give --industry and --city, or --resume <run_id>.[/]")
        raise typer.Exit(2)
    if live:
        if voice_note:
            console.print("[red]--voice-note never sends to real numbers; drop --live or --voice-note.[/]")
            raise typer.Exit(2)
        confirmation = typer.prompt(f'Type "{LIVE_CONFIRMATION}" to send to real businesses', default="")
        try:
            check_live_allowed(settings, confirmation)
        except LiveSendRefused as exc:
            console.print(f"[red]{exc}[/]")
            raise typer.Exit(1)
    store = None
    if cache_file:
        from .cache import import_cache
        from .db import Store

        store = Store(settings.db_path)
        console.print(f"Loaded {import_cache(store, cache_file)} cached pages.")
    try:
        config = load_config()
        if pool:
            config = config.model_copy(update={"candidate_pool": pool})
        r = run_pipeline(industry, city, target, settings, config, resume=resume, offline=offline, yes=yes,
                         send=send, live=live, voice_note=voice_note, handoff=handoff, auto_approve=auto_approve,
                         store=store, echo=console.print)
    except StageError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1)
    except (KeyError, ConfigError, LiveSendRefused) as exc:
        console.print(f"[red]{exc.args[0] if exc.args else exc}[/]")
        raise typer.Exit(1)
    if r:
        console.print(f"[green]Done.[/] Run {r.id}. Stats: bdagent stats --run {r.id}")


@app.command()
def profile(industry: str = typer.Option(...), city: str = typer.Option("Delhi NCR,Hyderabad")) -> None:
    """Generate (or show) the search profile for an industry without searching."""
    from .llm import get_llm
    from .profile import generate_profile, load_profile, save_profile, summarise_profile

    p = load_profile(industry)
    if p is None:
        p = generate_profile(industry, [c.strip() for c in city.split(",")], get_llm(_settings()))
        console.print(f"Written: {save_profile(p)}")
    console.print(summarise_profile(p))


@app.command()
def followup(
    simulate_days: int = typer.Option(0, help="Pretend this many days have passed (for demos)"),
    live: bool = typer.Option(False, help="Send to real businesses (needs typed confirmation)"),
    run_id: str = typer.Option(None, "--run", help="Run id (default: latest)"),
) -> None:
    """Check replies, stop finished sequences, send follow-ups that are due."""
    import httpx

    from .db import Store
    from .followup import run_followup
    from .safety import LIVE_CONFIRMATION, LiveSendRefused, check_live_allowed

    settings = _settings()
    if live:
        confirmation = typer.prompt(f'Type "{LIVE_CONFIRMATION}" to send to real businesses', default="")
        try:
            check_live_allowed(settings, confirmation)
        except LiveSendRefused as exc:
            console.print(f"[red]{exc}[/]")
            raise typer.Exit(1)
    store = Store(settings.db_path)
    run = store.get_run(run_id) if run_id else None
    with httpx.Client(follow_redirects=True) as client:
        out = run_followup(store, settings, load_config(), live=live, simulate_days=simulate_days, client=client,
                           echo=console.print, run=run)
    console.print(out)


@app.command()
def stats(
    run_id: str = typer.Option(None, "--run", help="Run id (default: latest)"),
    pull_checks: bool = typer.Option(False, help="Read 'Checked by you' / 'Edited by hand' from the Google Sheet"),
) -> None:
    """Cost, time and accuracy numbers for a run."""
    from .db import Store
    from .sheet import read_checks
    from .stats import compute_stats

    settings = _settings()
    store = Store(settings.db_path)
    run = store.get_run(run_id) if run_id else store.latest_run()
    if run is None:
        console.print("No runs yet. Start with: bdagent run --industry ... --city ...")
        raise typer.Exit(1)
    checks = None
    if pull_checks:
        url = run.counters.get("sheet_url")
        if not url:
            console.print("[red]This run has no Google Sheet; publish one first.[/]")
            raise typer.Exit(1)
        checks = read_checks(url, settings)
    st = compute_stats(run, store, checks, load_config().prices)
    t = Table(title=f"Run {run.id}: {run.industry} / {run.city}")
    t.add_column("Metric")
    t.add_column("Value", overflow="fold")
    for k, v in st.items():
        t.add_row(k, "-" if v is None else str(v))
    console.print(t)
    console.print("cost_usd = calls and tokens this run used × paid rates (prices in bdagent/stats.py), not a bill. "
                  "On free tiers (Gemini free key, Serper sign-up searches, Google Maps monthly free calls) the "
                  "actual charge is usually $0.")


@app.command()
def suppress(value: str = typer.Argument(..., help="Email, LinkedIn URL or phone that asked not to be contacted")) -> None:
    """Never contact this address or number again."""
    from .db import Store

    Store(_settings().db_path).suppress(value, "manual")
    console.print(f"Suppressed: {value.lower()}")


@app.command()
def export(run_id: str = typer.Option(None, "--run"), out: str = typer.Option(..., help="e.g. samples/repair-hyderabad")) -> None:
    """Write a run's CSVs and its offline cache (cache.json) to a folder you can commit."""
    import shutil
    from pathlib import Path

    from .cache import export_cache
    from .db import Store
    from .sheet import write_csv

    store = Store(_settings().db_path)
    run = store.get_run(run_id) if run_id else store.latest_run()
    folder = Path(out)
    tmp = write_csv(run, store, folder / ".tmp").parent
    folder.mkdir(parents=True, exist_ok=True)
    for f in tmp.glob("*.csv"):
        shutil.move(str(f), folder / f.name)
    shutil.rmtree(folder / ".tmp", ignore_errors=True)
    n = export_cache(store, folder / "cache.json")
    console.print(f"Exported run {run.id} to {folder} ({n} cached pages).")


if __name__ == "__main__":
    app()


BROWSER_DELAY_SECONDS = 3  # give the server a moment before opening the page


@app.command()
def ui(port: int = typer.Option(8501, help="Port for the local page")) -> None:
    """Open the Outreach screen (Human Archive) in your browser (safe mode only)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    try:
        import streamlit  # noqa: F401
    except ImportError:
        typer.echo('Install the UI first: pip install -e ".[ui]"')
        raise typer.Exit(1)
    import threading
    import time
    import webbrowser

    app_file = Path(__file__).parent / "ui" / "app.py"
    root = app_file.parents[2]  # the page reads .env, config.yaml and profiles/ from here
    db = Path(_settings().db_path)
    env = {**os.environ, "BDAGENT_DB": str(db if db.is_absolute() else root / db)}
    url = f"http://localhost:{port}"

    def open_browser() -> None:
        time.sleep(BROWSER_DELAY_SECONDS)
        webbrowser.open(url)

    typer.echo(f"Opening {url} … (Ctrl+C to stop)")
    threading.Thread(target=open_browser, daemon=True).start()
    # Headless: Streamlit's first run otherwise stops on an email prompt and offers to install files.
    raise typer.Exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app_file),
                                      "--server.port", str(port), "--server.headless", "true",
                                      "--browser.gatherUsageStats", "false"], env=env, cwd=str(root)))
