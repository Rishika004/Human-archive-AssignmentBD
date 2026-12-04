"""Gmail API sender (OAuth desktop flow; token cached in token.json)."""
from __future__ import annotations

import base64
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.readonly"]


class GmailSender:
    def __init__(self, settings):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        token = Path(settings.gmail_token_file)
        creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(settings.gmail_credentials_file, SCOPES)
            creds = flow.run_local_server(port=0)
            token.write_text(creds.to_json(), encoding="utf-8")
        self.service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.sender_name = settings.sender_name

    def send(self, to: str, subject: str, body: str, thread_id: str | None = None) -> tuple[str, str]:
        msg = MIMEText(body, "plain", "utf-8")
        msg["To"], msg["Subject"] = to, subject
        payload = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
        if thread_id:
            payload["threadId"] = thread_id
        out = self.service.users().messages().send(userId="me", body=payload).execute()
        return out["id"], out["threadId"]

    def _thread(self, thread_id: str) -> list[dict]:
        t = self.service.users().threads().get(userId="me", id=thread_id, format="metadata",
                                               metadataHeaders=["From"]).execute()
        return t.get("messages", [])

    @staticmethod
    def _from(m: dict) -> str:
        return next((h["value"] for h in m.get("payload", {}).get("headers", []) if h["name"].lower() == "from"), "")

    def replies_since(self, thread_id: str, after: datetime) -> bool:
        cutoff = after.timestamp() * 1000
        return any("SENT" not in m.get("labelIds", []) and int(m.get("internalDate", 0)) > cutoff
                   and "mailer-daemon" not in self._from(m).lower() for m in self._thread(thread_id))

    def bounced(self, thread_id: str) -> bool:
        return any(x in self._from(m).lower() for m in self._thread(thread_id) for x in ("mailer-daemon", "postmaster"))
