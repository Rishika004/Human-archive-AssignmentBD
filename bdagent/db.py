"""SQLite store. Models are stored as JSON documents keyed by id, with a few indexed columns."""
from __future__ import annotations

import json
import functools
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import TypeVar

from pydantic import BaseModel

from bdagent.models import Business, Contact, Event, Evidence, Message, Run

T = TypeVar("T", bound=BaseModel)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, doc TEXT, started_at TEXT);
CREATE TABLE IF NOT EXISTS businesses (id TEXT PRIMARY KEY, run_id TEXT, status TEXT, doc TEXT);
CREATE TABLE IF NOT EXISTS evidence (business_id TEXT, field TEXT, source_url TEXT, doc TEXT);
CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, fetched_at TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS contacts (id TEXT PRIMARY KEY, business_id TEXT, doc TEXT);
CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, business_id TEXT, channel TEXT, doc TEXT);
CREATE TABLE IF NOT EXISTS events (business_id TEXT, at TEXT, doc TEXT);
CREATE TABLE IF NOT EXISTS suppression (value TEXT PRIMARY KEY, reason TEXT, at TEXT);
CREATE INDEX IF NOT EXISTS ix_b_run ON businesses(run_id);
CREATE INDEX IF NOT EXISTS ix_e_b ON evidence(business_id);
"""


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path: str):
        self.path = path
        # One connection shared by the worker threads; every method holds this lock (see _locked below).
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.RLock()
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur

    @staticmethod
    def _load(model: type[T], rows) -> list[T]:
        return [model.model_validate_json(r[0]) for r in rows]

    # runs
    def create_run(self, industry: str, city: str) -> Run:
        run = Run(id=new_id(), industry=industry, city=city, started_at=_now())
        self.save_run(run)
        return run

    def save_run(self, run: Run) -> None:
        self._exec("INSERT OR REPLACE INTO runs VALUES (?,?,?)", (run.id, run.model_dump_json(), run.started_at.isoformat()))

    def get_run(self, run_id: str) -> Run:
        rows = self.conn.execute("SELECT doc FROM runs WHERE id=?", (run_id,)).fetchall()
        if not rows:
            raise KeyError(f"No run {run_id!r} in {self.path}")
        return self._load(Run, rows)[0]

    def latest_run(self) -> Run | None:
        rows = self.conn.execute("SELECT doc FROM runs ORDER BY started_at DESC LIMIT 1").fetchall()
        return self._load(Run, rows)[0] if rows else None

    def runs(self) -> list[Run]:
        return self._load(Run, self.conn.execute("SELECT doc FROM runs ORDER BY started_at").fetchall())

    def bump_counter(self, run_id: str, key: str, amount: float = 1.0) -> None:
        run = self.get_run(run_id)
        run.counters[key] = run.counters.get(key, 0) + amount
        self.save_run(run)

    def set_counter(self, run_id: str, key: str, value) -> None:
        run = self.get_run(run_id)
        run.counters[key] = value
        self.save_run(run)

    # businesses
    def upsert_business(self, b: Business) -> None:
        self._exec("INSERT OR REPLACE INTO businesses VALUES (?,?,?,?)", (b.id, b.run_id, b.status, b.model_dump_json()))

    def businesses(self, run_id: str, status: str | None = None) -> list[Business]:
        if status:
            rows = self.conn.execute("SELECT doc FROM businesses WHERE run_id=? AND status=? ORDER BY rowid", (run_id, status))
        else:
            rows = self.conn.execute("SELECT doc FROM businesses WHERE run_id=? ORDER BY rowid", (run_id,))
        return self._load(Business, rows.fetchall())

    def business(self, business_id: str) -> Business:
        return self._load(Business, self.conn.execute("SELECT doc FROM businesses WHERE id=?", (business_id,)).fetchall())[0]

    def businesses_by_place(self, place_id: str) -> list[Business]:
        rows = self.conn.execute("SELECT doc FROM businesses WHERE json_extract(doc, '$.place_id')=?", (place_id,))
        return self._load(Business, rows.fetchall())

    # evidence
    def add_evidence(self, business_id: str, ev: Evidence) -> None:
        self._exec("INSERT INTO evidence VALUES (?,?,?,?)", (business_id, ev.field, ev.source_url, ev.model_dump_json()))

    def evidence(self, business_id: str) -> list[Evidence]:
        return self._load(Evidence, self.conn.execute("SELECT doc FROM evidence WHERE business_id=? ORDER BY rowid", (business_id,)).fetchall())

    def replace_evidence(self, business_id: str, items: list[Evidence]) -> None:
        self._exec("DELETE FROM evidence WHERE business_id=?", (business_id,))
        for ev in items:
            self.add_evidence(business_id, ev)

    def set_evidence_verified(self, business_id: str, field: str, source_url: str, verified: bool) -> None:
        items = self.evidence(business_id)
        for ev in items:
            if ev.field == field and ev.source_url == source_url:
                ev.verified = verified
        self.replace_evidence(business_id, items)

    # pages
    def cache_page(self, url: str, text: str) -> None:
        self._exec("INSERT OR REPLACE INTO pages VALUES (?,?,?)", (url, _now().isoformat(), text))

    def page(self, url: str) -> str | None:
        row = self.conn.execute("SELECT text FROM pages WHERE url=?", (url,)).fetchone()
        return row[0] if row else None

    def all_pages(self) -> dict[str, str]:
        return dict(self.conn.execute("SELECT url, text FROM pages").fetchall())

    # contacts
    def upsert_contact(self, c: Contact) -> None:
        self._exec("INSERT OR REPLACE INTO contacts VALUES (?,?,?)", (c.id, c.business_id, c.model_dump_json()))

    def contacts(self, business_id: str) -> list[Contact]:
        return self._load(Contact, self.conn.execute("SELECT doc FROM contacts WHERE business_id=? ORDER BY rowid", (business_id,)).fetchall())

    def delete_contacts(self, business_id: str) -> None:
        self._exec("DELETE FROM contacts WHERE business_id=?", (business_id,))

    # messages
    def add_message(self, m: Message) -> None:
        self._exec("INSERT OR REPLACE INTO messages VALUES (?,?,?,?)", (m.id, m.business_id, m.channel, m.model_dump_json()))

    update_message = add_message

    def messages(self, run_id: str, channel: str | None = None) -> list[Message]:
        sql = "SELECT m.doc FROM messages m JOIN businesses b ON b.id=m.business_id WHERE b.run_id=?"
        args: tuple = (run_id,)
        if channel:
            sql += " AND m.channel=?"
            args += (channel,)
        return self._load(Message, self.conn.execute(sql + " ORDER BY m.rowid", args).fetchall())

    def business_messages(self, business_id: str) -> list[Message]:
        rows = self.conn.execute("SELECT doc FROM messages WHERE business_id=? ORDER BY rowid", (business_id,))
        return self._load(Message, rows.fetchall())

    def all_messages(self) -> list[Message]:
        return self._load(Message, self.conn.execute("SELECT doc FROM messages ORDER BY rowid").fetchall())

    # events
    def add_event(self, e: Event) -> None:
        self._exec("INSERT INTO events VALUES (?,?,?)", (e.business_id, e.at.isoformat(), e.model_dump_json()))

    def events(self, business_id: str) -> list[Event]:
        return self._load(Event, self.conn.execute("SELECT doc FROM events WHERE business_id=? ORDER BY rowid", (business_id,)).fetchall())

    # suppression
    def suppress(self, value: str, reason: str) -> None:
        self._exec("INSERT OR REPLACE INTO suppression VALUES (?,?,?)", (value.lower(), reason, _now().isoformat()))

    def is_suppressed(self, value: str | None) -> bool:
        if not value:
            return False
        return self.conn.execute("SELECT 1 FROM suppression WHERE value=?", (value.lower(),)).fetchone() is not None


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        with self._lock:
            return fn(self, *a, **kw)
    return wrapper


for _name, _fn in list(vars(Store).items()):
    if callable(_fn) and not _name.startswith("__") and not isinstance(_fn, staticmethod):
        setattr(Store, _name, _locked(_fn))
