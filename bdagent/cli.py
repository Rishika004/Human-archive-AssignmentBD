"""Command line: bdagent doctor | run | profile | followup | stats."""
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
        r = run_pipeline(industry, city, target, settings, load_config(), resume=resume, offline=offline, yes=yes,
                         send=send, live=live, voice_note=voice_note, handoff=handoff, auto_approve=auto_approve,
                         store=store, echo=console.print)
    except StageError as exc:
        console.print(f"[red]{exc}[/]")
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


if __name__ == "__main__":
    app()
