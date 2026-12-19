"""Interfaces the core depends on. Providers and infra implement these."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel

from app.core.models import Action, ActionEvent, ActionStatus, Student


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

    def add(self, student: Student) -> None: ...


class EventBus(Protocol):
    def publish(self, topic: str, data: dict[str, Any]) -> None: ...
