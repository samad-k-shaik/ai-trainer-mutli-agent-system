"""Fake providers for tests and offline dev. Records calls; never touches the network."""

from __future__ import annotations

import itertools

from app.core.ports import DraftRef, SentRef


class FakeMailProvider:
    def __init__(self, fail_sends: int = 0) -> None:
        self.drafts: dict[str, dict] = {}
        self.sent: list[dict] = []
        self.deleted: list[str] = []
        self._ids = itertools.count(1)
        self._fail_sends = fail_sends

    def create_draft(self, owner_id, to, subject, html, thread_id=None) -> DraftRef:
        draft_id = f"draft_{next(self._ids)}"
        self.drafts[draft_id] = {"to": to, "subject": subject, "html": html,
                                 "thread_id": thread_id}
        return DraftRef(draft_id=draft_id)

    def update_draft(self, owner_id, draft_id, to, subject, html) -> DraftRef:
        self.drafts[draft_id].update({"to": to, "subject": subject, "html": html})
        return DraftRef(draft_id=draft_id)

    def send_draft(self, owner_id, draft_id) -> SentRef:
        if self._fail_sends > 0:
            self._fail_sends -= 1
            raise RuntimeError("simulated Gmail 503")
        draft = self.drafts.pop(draft_id)
        n = len(self.sent) + 1
        self.sent.append(draft)
        return SentRef(message_id=f"msg_{n}", thread_id=draft["thread_id"] or f"thread_{n}")

    def delete_draft(self, owner_id, draft_id) -> None:
        self.drafts.pop(draft_id, None)
        self.deleted.append(draft_id)
