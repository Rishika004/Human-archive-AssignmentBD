"""Safe mode: every outgoing message goes to the operator's own test contacts unless --live."""
from __future__ import annotations

from typing import Literal

from bdagent.settings import Settings

LIVE_CONFIRMATION = "SEND TO REAL BUSINESSES"

_TEST_FIELD = {"email": "test_email", "linkedin": "test_linkedin_url", "phone": "test_phone"}


class LiveSendRefused(Exception):
    pass


def _missing_tests(settings: Settings) -> list[str]:
    return [f.upper() for f in _TEST_FIELD.values() if not getattr(settings, f)]


def resolve_recipient(
    channel: Literal["email", "linkedin", "phone"], real: str, settings: Settings, live: bool
) -> str:
    """Return who actually receives the message. Never falls through to `real` by accident."""
    if live:
        missing = _missing_tests(settings)
        if missing:
            raise LiveSendRefused(
                f"--live refused: set {', '.join(missing)} in .env first (run `bdagent doctor`)."
            )
        return real
    test = getattr(settings, _TEST_FIELD[channel])
    if not test:
        raise LiveSendRefused(
            f"Safe mode needs {_TEST_FIELD[channel].upper()} in .env to send {channel} messages "
            "(run `bdagent doctor`)."
        )
    return test


def check_live_allowed(settings: Settings, confirmation: str | None) -> None:
    missing = _missing_tests(settings)
    if missing:
        raise LiveSendRefused(f"--live refused: set {', '.join(missing)} in .env first.")
    if confirmation != LIVE_CONFIRMATION:
        raise LiveSendRefused(f'--live refused: type exactly "{LIVE_CONFIRMATION}" to confirm.')
