"""Fake providers for tests and offline dev. Records calls; never touches the network."""

from __future__ import annotations

import itertools

from app.core.models import DeckOutline, EventPayload
from app.core.ports import DeckRef, DraftRef, EventRef, SentRef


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


class FakeCalendarProvider:
    def __init__(self, fail_creates: int = 0) -> None:
        self.events: dict[str, EventPayload] = {}
        self.create_calls = 0
        self._fail = fail_creates

    def create_event(self, owner_id: str, event_id: str, payload: EventPayload) -> EventRef:
        self.create_calls += 1
        if self._fail > 0:
            self._fail -= 1
            raise RuntimeError("simulated Calendar 503")
        self.events.setdefault(event_id, payload)  # same id twice never duplicates
        return EventRef(event_id=event_id, html_link=f"https://calendar.example/{event_id}",
                        meet_link="https://meet.example/abc-defg-hij" if payload.add_meet else "")


class FakeSlidesProvider:
    def __init__(self) -> None:
        self.decks: dict[str, DeckOutline] = {}
        self.shared: list[tuple[str, list[str]]] = []

    def build_deck(self, owner_id: str, outline: DeckOutline) -> DeckRef:
        deck_id = f"deck_{len(self.decks) + 1}"
        self.decks[deck_id] = outline
        return DeckRef(deck_id=deck_id, url=f"https://slides.example/{deck_id}")

    def share(self, owner_id: str, deck_id: str, emails: list[str]) -> None:
        self.shared.append((deck_id, list(emails)))
