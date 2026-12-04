"""LinkedIn through Unipile (https://developer.unipile.com). Invites, first DMs and reply checks."""
from __future__ import annotations

import re
from datetime import datetime

import httpx


def public_id(profile_url: str) -> str:
    m = re.search(r"linkedin\.com/in/([^/?#]+)", profile_url)
    if not m:
        raise ValueError(f"not a LinkedIn profile URL: {profile_url}")
    return m.group(1)


class UnipileSender:
    def __init__(self, settings, client: httpx.Client):
        self.base = f"https://{settings.unipile_dsn}/api/v1"
        self.account = settings.unipile_account_id
        self.client = client
        self.headers = {"X-API-KEY": settings.unipile_api_key, "accept": "application/json"}
        self._profiles: dict[str, dict] = {}

    def _profile(self, profile_url: str) -> dict:
        pid = public_id(profile_url)
        if pid not in self._profiles:
            r = self.client.get(f"{self.base}/users/{pid}", params={"account_id": self.account},
                                headers=self.headers, timeout=30)
            r.raise_for_status()
            self._profiles[pid] = r.json()
        return self._profiles[pid]

    def is_connected(self, profile_url: str) -> bool:
        p = self._profile(profile_url)
        return bool(p.get("is_relationship")) or p.get("network_distance") in ("FIRST_DEGREE", "DISTANCE_1")

    def invite(self, profile_url: str, note: str) -> str:
        body = {"provider_id": self._profile(profile_url)["provider_id"], "account_id": self.account,
                "message": note[:300]}
        r = self.client.post(f"{self.base}/users/invite", json=body, headers=self.headers, timeout=30)
        r.raise_for_status()
        data = r.json() if r.content else {}
        return data.get("invitation_id") or data.get("id") or "sent"

    def send_dm(self, profile_url: str, text: str) -> str:
        """Start a chat (only works with 1st-degree connections). Returns the chat id."""
        form = [("account_id", (None, self.account)),
                ("attendees_ids", (None, self._profile(profile_url)["provider_id"])), ("text", (None, text))]
        r = self.client.post(f"{self.base}/chats", files=form, headers=self.headers, timeout=30)
        r.raise_for_status()
        return r.json()["chat_id"]

    def has_reply(self, chat_id: str, after: datetime) -> bool:
        r = self.client.get(f"{self.base}/chats/{chat_id}/messages", params={"limit": 50},
                            headers=self.headers, timeout=30)
        r.raise_for_status()
        for item in r.json().get("items", []):
            if item.get("is_sender") in (1, True):
                continue
            ts = item.get("timestamp")
            if ts and datetime.fromisoformat(ts.replace("Z", "+00:00")) > after:
                return True
        return False
