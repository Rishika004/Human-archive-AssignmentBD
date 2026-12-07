"""Shared data models. Every extracted fact is Evidence: a value, its source page and an exact quote."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Status = Literal["candidate", "verified", "needs_review", "rejected"]
Confidence = Literal["verified", "single_source", "dropped"]
Channel = Literal["email", "linkedin_invite", "linkedin_dm", "whatsapp_voice", "whatsapp_text", "callflow_call"]


class Evidence(BaseModel):
    field: str
    value: str
    source_url: str
    quote: str
    verified: bool = False


class Business(BaseModel):
    id: str
    run_id: str
    name: str
    place_id: str | None = None
    website: str | None = None
    maps_url: str | None = None
    phone: str | None = None
    address: str | None = None
    sub_type: str | None = None
    city: str
    locality: str | None = None
    num_sites: int = 1
    brand_dealer: bool = False  # its listing linked to a brand's site: a name search finds the brand's staff
    rating: float | None = None
    review_count: int = 0
    worker_estimate: int | None = None
    worker_method: str | None = None
    tasks: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    score: float = 0.0
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    priority: str | None = None
    rank: int | None = None
    why: str | None = None
    first_channel: str | None = None
    status: Status = "candidate"
    reject_reason: str | None = None
    stage_done: list[str] = Field(default_factory=list)


class Contact(BaseModel):
    id: str
    business_id: str
    role: Literal["primary", "backup"]
    name: str
    title: str | None = None
    linkedin_url: str | None = None
    email: str | None = None
    email_status: Literal["found", "pattern_mx", "generic", "none"] = "none"
    phone: str | None = None
    confidence: Confidence = "single_source"
    sources: list[str] = Field(default_factory=list)


class Message(BaseModel):
    id: str
    contact_id: str | None
    business_id: str
    channel: Channel
    step: int
    subject: str | None = None
    body: str
    approved: bool = False
    cancelled: bool = False
    sent_at: datetime | None = None
    real_recipient: str | None = None
    actual_recipient: str | None = None
    external_id: str | None = None
    thread_id: str | None = None
    live: bool | None = None  # mode it was sent in; a sequence never mixes safe and live


class Event(BaseModel):
    message_id: str | None = None
    business_id: str
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    at: datetime


class Run(BaseModel):
    id: str
    industry: str
    city: str
    started_at: datetime
    finished_at: datetime | None = None
    counters: dict[str, Any] = Field(default_factory=dict)
