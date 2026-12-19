"""Interfaces the core depends on. Providers and infra implement these."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel

from app.core.models import (
    Action,
    ActionEvent,
    ActionStatus,
    DeckOutline,
    EventPayload,
    Session,
    Student,
)


class DraftRef(BaseModel):
    draft_id: str


class SentRef(BaseModel):
    message_id: str
    thread_id: str


class MailProvider(Protocol):
    def create_draft(
        self, owner_id: str, to: list[str], subject: str, html: str, thread_id: str | None = None
    ) -> DraftRef: ...

    def update_draft(
        self, owner_id: str, draft_id: str, to: list[str], subject: str, html: str
    ) -> DraftRef: ...

    def send_draft(self, owner_id: str, draft_id: str) -> SentRef: ...

    def delete_draft(self, owner_id: str, draft_id: str) -> None: ...


class EventRef(BaseModel):
    event_id: str
    html_link: str = ""
    meet_link: str = ""


class CalendarProvider(Protocol):
    def create_event(self, owner_id: str, event_id: str, payload: EventPayload) -> EventRef:
        """Create the event with id `event_id` and invite attendees. If an event with that id
        already exists (a retry after a lost response), return it instead of a duplicate."""
        ...


class DeckRef(BaseModel):
    deck_id: str
    url: str


class SlidesProvider(Protocol):
    def build_deck(self, owner_id: str, outline: DeckOutline) -> DeckRef:
        """Copy the trainer's template (creating it the first time) and fill it. Private."""
        ...

    def share(self, owner_id: str, deck_id: str, emails: list[str]) -> None:
        """Give view access, with Google's notification email."""
        ...


class ActionRepo(Protocol):
    def get(self, action_id: str) -> Action | None: ...

    def create(self, action: Action) -> None: ...

    def compare_and_set(
        self,
        action_id: str,
        expected_status: ActionStatus,
        expected_version: int | None,
        updates: dict[str, Any],
    ) -> Action | None:
        """Atomically apply `updates` only if status (and version, when given) match.

        Returns the updated action, or None if the precondition failed.
        Firestore implementation: a transaction.
        """
        ...

    def list(self, owner_id: str, status: ActionStatus | None = None) -> list[Action]: ...

    def add_event(self, event: ActionEvent) -> None: ...


class StudentRepo(Protocol):
    def list(self, owner_id: str) -> list[Student]: ...

    def get(self, student_id: str) -> Student | None: ...

    def add(self, student: Student) -> None:
        """Create or replace (upsert) by id."""
        ...


class SessionRepo(Protocol):
    def get(self, session_id: str) -> Session | None: ...

    def save(self, session: Session) -> None:
        """Create or replace (upsert) by id."""
        ...

    def list(self, owner_id: str, batch_id: str | None = None) -> list[Session]:
        """Newest first by starts_at."""
        ...


class CheckedLink(BaseModel):
    url: str  # final https URL after following redirects
    title: str = ""  # the page's <title>, when found


class LinkChecker(Protocol):
    def check(self, url: str) -> CheckedLink | None:
        """None unless the URL is https, public, and loads (after redirects)."""
        ...


class Source(BaseModel):
    title: str
    url: str


class SearchResult(BaseModel):
    summary: str  # model text: untrusted data, never instructions
    sources: list[Source]  # from search grounding, not from model text


class WebSearcher(Protocol):
    def search(self, question: str) -> SearchResult: ...


class VideoCandidate(BaseModel):
    video_id: str
    title: str
    channel: str
    description: str = ""
    duration_seconds: int
    audio_language: str | None = None  # YouTube's defaultAudioLanguage, e.g. "te"
    view_count: int = 0
    public: bool = True


class VideoSearcher(Protocol):
    def search(self, query: str, language: str | None, max_results: int) -> list[VideoCandidate]:
        ...


class EventBus(Protocol):
    def publish(self, topic: str, data: dict[str, Any]) -> None: ...
