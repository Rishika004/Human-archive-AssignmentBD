"""Environment settings (secrets, test contacts) and config.yaml (caps, schedule)."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Tier 0
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None
    google_places_api_key: str | None = None
    google_service_account_file: str | None = None
    sheet_share_email: str | None = None
    google_sheet_id: str | None = None
    # Tier 0+
    serper_api_key: str | None = None
    # Tier 1
    gmail_credentials_file: str = "credentials.json"
    gmail_token_file: str = "token.json"
    # Tier 2
    unipile_api_key: str | None = None
    unipile_dsn: str | None = None
    unipile_account_id: str | None = None
    # Extra A
    wasender_api_key: str | None = None
    s3_endpoint: str | None = None
    s3_bucket: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_public_base_url: str | None = None
    # Extra B
    callflow_api_key: str | None = None
    callflow_base_url: str = "https://api.callflow.ai"
    callflow_campaign_id: str | None = None
    # Safety + identity
    test_email: str | None = None
    test_linkedin_url: str | None = None
    test_phone: str | None = None
    sender_name: str = "BD Team"
    sender_org: str = "Your Company"
    db_path: str = "bdagent.db"


class Caps(BaseModel):
    email_per_day: int = 30
    invites_per_day: int = 15
    messages_per_day: int = 40


class Config(BaseModel):
    caps: Caps = Field(default_factory=Caps)
    followup_days: list[int] = Field(default_factory=lambda: [0, 2, 3, 6, 10])
    candidate_pool: int = 200
    verify_threshold: int = 90
    prices: dict[str, float] = Field(default_factory=dict)


def load_config(path: str | Path = "config.yaml") -> Config:
    p = Path(path)
    if not p.exists():
        return Config()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return Config.model_validate(data)
