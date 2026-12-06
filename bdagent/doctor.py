"""`bdagent doctor`: what works with the keys you have, and exactly how to fix what does not."""
from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

Row = tuple[str, str, bool, str]


def doctor(settings) -> list[Row]:
    s = settings
    sa = s.google_service_account_file or "service_account.json"
    rows: list[Row] = [
        ("Tier 0", "LLM", bool(s.anthropic_api_key or s.gemini_api_key),
         "Set ANTHROPIC_API_KEY (https://console.anthropic.com) or GEMINI_API_KEY (https://aistudio.google.com/apikey)"),
        ("Tier 0", "Google Places", bool(s.google_places_api_key),
         "Set GOOGLE_PLACES_API_KEY: https://console.cloud.google.com/apis/library/places.googleapis.com"),
        ("Tier 0", "Google Sheet (else CSV only)", Path(sa).exists(),
         f"Put a service-account JSON at {sa} (GOOGLE_SERVICE_ACCOUNT_FILE) and enable Sheets + Drive APIs: "
         "https://console.cloud.google.com/apis/library/sheets.googleapis.com"),
        ("Tier 0", "Serper (LinkedIn people, job ads)", bool(s.serper_api_key),
         "Optional, finds more decision-makers. Set SERPER_API_KEY: https://serper.dev (2,500 free searches)"),
        ("Tier 0", "Hunter (personal emails seen on web pages)", bool(s.hunter_api_key),
         "Optional. Set HUNTER_API_KEY: https://hunter.io/api-keys (free: 50 emails a month)"),
        ("Tier 1", "Gmail sending", Path(s.gmail_credentials_file).exists(),
         f"Download an OAuth client (Desktop app) as {s.gmail_credentials_file}: "
         "https://developers.google.com/gmail/api/quickstart/python"),
        ("Tier 1", "TEST_EMAIL (safe-mode recipient)", bool(s.test_email), "Set TEST_EMAIL to your own address"),
        ("Tier 2", "LinkedIn via Unipile", bool(s.unipile_api_key and s.unipile_dsn and s.unipile_account_id),
         "Set UNIPILE_API_KEY, UNIPILE_DSN, UNIPILE_ACCOUNT_ID: https://www.unipile.com"),
        ("Tier 2", "TEST_LINKEDIN_URL (safe-mode recipient)", bool(s.test_linkedin_url),
         "Set TEST_LINKEDIN_URL to your own (or a friend's) LinkedIn profile URL"),
        ("Extra A", "WhatsApp voice note (WaSender)", bool(s.wasender_api_key),
         "Set WASENDER_API_KEY (use a separate test number): https://wasenderapi.com"),
        ("Extra A", "TEST_PHONE (voice-note recipient)", bool(s.test_phone), "Set TEST_PHONE to your own WhatsApp number"),
        ("Extra A", "ffmpeg on PATH", shutil.which("ffmpeg") is not None, "Install ffmpeg: https://ffmpeg.org/download.html"),
        ("Extra A", "edge-tts installed", importlib.util.find_spec("edge_tts") is not None,
         'pip install -e ".[voice]"'),
        ("Extra B", "CallFlow handoff", bool(s.callflow_api_key and s.callflow_campaign_id),
         "Set CALLFLOW_API_KEY and CALLFLOW_CAMPAIGN_ID from a separate demo workspace: CallFlow → Settings → API keys"),
    ]
    return rows
