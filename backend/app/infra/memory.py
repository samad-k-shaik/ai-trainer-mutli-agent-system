"""In-memory repositories for local dev and tests. Firestore versions implement the same ports."""

from __future__ import annotations

import threading
from typing import Any

from app.core.models import Action, ActionEvent, ActionStatus, Student


class InMemoryActionRepo:
    def __init__(self) -> None:
        self._items: dict[str, Action] = {}
        self.events: list[ActionEvent] = []
        self._lock = threading.Lock()

    def get(self, action_id: str) -> Action | None:
        item = self._items.get(action_id)
        return item.model_copy(deep=True) if item else None

    def create(self, action: Action) -> None:
        with self._lock:
            self._items[action.id] = action.model_copy(deep=True)

    def compare_and_set(
        self,
        action_id: str,
        expected_status: ActionStatus,
        expected_version: int | None,
        updates: dict[str, Any],
    ) -> Action | None:
        with self._lock:  # stands in for a Firestore transaction
            current = self._items.get(action_id)
            if current is None or current.status != expected_status:
                return None
            if expected_version is not None and current.version != expected_version:
                return None
            updated = current.model_copy(update=updates, deep=True)
            self._items[action_id] = updated
            return updated.model_copy(deep=True)

    def list(self, owner_id: str, status: ActionStatus | None = None) -> list[Action]:
        items = [a for a in self._items.values() if a.owner_id == owner_id]
        if status is not None:
            items = [a for a in items if a.status == status]
        return sorted((a.model_copy(deep=True) for a in items), key=lambda a: a.created_at,
                      reverse=True)

    def add_event(self, event: ActionEvent) -> None:
        self.events.append(event)


class InMemoryStudentRepo:
    def __init__(self, students: list[Student] | None = None) -> None:
        self._items: dict[str, Student] = {s.id: s for s in students or []}

    def list(self, owner_id: str) -> list[Student]:
        return [s for s in self._items.values() if s.owner_id == owner_id]

    def add(self, student: Student) -> None:
        self._items[student.id] = student


class InMemoryEventBus:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict[str, Any]]] = []

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        self.published.append((topic, data))
