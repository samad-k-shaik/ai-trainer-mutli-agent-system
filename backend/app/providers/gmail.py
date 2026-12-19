"""GmailProvider: implements core.ports.MailProvider with the Gmail API."""

from __future__ import annotations

import base64
from email.message import EmailMessage

from googleapiclient.discovery import build

from app.core.ports import DraftRef, SentRef
from app.providers.google_auth import GoogleAuth


def _raw(to: list[str], subject: str, html: str) -> str:
    msg = EmailMessage()
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content("This email is best viewed in an HTML-capable client.")
    msg.add_alternative(html, subtype="html")
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


class GmailProvider:
    def __init__(self, auth: GoogleAuth):
        self._auth = auth

    def _svc(self, owner_id: str):
        return build("gmail", "v1", credentials=self._auth.credentials(owner_id),
                     cache_discovery=False)

    def create_draft(self, owner_id, to, subject, html, thread_id=None) -> DraftRef:
        message = {"raw": _raw(to, subject, html)}
        if thread_id:
            message["threadId"] = thread_id
        res = self._svc(owner_id).users().drafts().create(
            userId="me", body={"message": message}
        ).execute()
        return DraftRef(draft_id=res["id"])

    def update_draft(self, owner_id, draft_id, to, subject, html) -> DraftRef:
        res = self._svc(owner_id).users().drafts().update(
            userId="me", id=draft_id, body={"message": {"raw": _raw(to, subject, html)}}
        ).execute()
        return DraftRef(draft_id=res["id"])

    def send_draft(self, owner_id, draft_id) -> SentRef:
        res = self._svc(owner_id).users().drafts().send(
            userId="me", body={"id": draft_id}
        ).execute()
        return SentRef(message_id=res["id"], thread_id=res["threadId"])

    def delete_draft(self, owner_id, draft_id) -> None:
        self._svc(owner_id).users().drafts().delete(userId="me", id=draft_id).execute()
