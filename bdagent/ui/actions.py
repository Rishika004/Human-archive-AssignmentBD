"""What the screen's buttons do. Every call passes live=False: the screen can never reach a real business."""
from __future__ import annotations

import time

import httpx

from .. import send as send_pkg
from ..followup import run_followup
from ..pipeline import run_pipeline

# On the screen, safe-mode sends go to the user's own test contacts, a handful at a time, so the 20-90 s
# human-pace gaps used for real outreach are shortened to keep the demo watchable. Daily caps still apply.
DEMO_GAP_SECONDS = 2


def _short_sleep(seconds: float) -> None:
    time.sleep(min(seconds, DEMO_GAP_SECONDS))


def start_run(industry: str, cities: list[str], target: int, pool: int, settings, config, store, *,
              resume: str | None = None, on_stage=None, echo=print):
    config = config.model_copy(update={"candidate_pool": pool})
    return run_pipeline(industry, ",".join(cities), target, settings, config, resume=resume, store=store,
                        on_stage=on_stage, echo=echo, live=False, send=False)


def send(store, run, settings, config, *, echo=print) -> dict[str, int]:
    return send_pkg.send_due(run, store, settings, config, live=False, sleep=_short_sleep, echo=echo)


def voice_notes(store, run, settings, config, *, echo=print) -> int:
    from ..cache import CachedLLM
    from ..extras.voice_note import run_voice_notes
    from ..llm import get_llm
    from ..profile import load_profile

    profile = load_profile(run.industry)
    with httpx.Client(follow_redirects=True) as client:
        return run_voice_notes(run, profile, store, settings, CachedLLM(get_llm(settings), store), client,
                               live=False, echo=echo)


def follow_up(store, run, settings, config, days: int, *, echo=print) -> dict[str, int]:
    return run_followup(store, settings, config, live=False, simulate_days=days, run=run, sleep=_short_sleep,
                        echo=echo)
