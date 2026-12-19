"""Firestore repositories. Same ports as app/infra/memory.py.

Collections (docs/architecture.md, Data model): `actions`, `action_events`, `students`,
`connections/{owner_id}_google`. Every document carries `owner_id`.
"""

from __future__ import annotations

from typing import Any, Protocol

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel

from app.core.models import Action, ActionEvent, ActionStatus, Session, Student, utcnow


def _doc(model: BaseModel) -> dict[str, Any]:
    # Python mode keeps datetimes as Firestore timestamps; enums are str subclasses.
    return model.model_dump(mode="python")


class FirestoreActionRepo:
    def __init__(self, db: firestore.Client) -> None:
        self._db = db
        self._actions = db.collection("actions")
        self._events = db.collection("action_events")

    def get(self, action_id: str) -> Action | None:
        snap = self._actions.document(action_id).get()
        return Action.model_validate(snap.to_dict()) if snap.exists else None

    def create(self, action: Action) -> None:
        self._actions.document(action.id).create(_doc(action))  # fails if the id exists

    def compare_and_set(
        self,
        action_id: str,
        expected_status: ActionStatus,
        expected_version: int | None,
        updates: dict[str, Any],
    ) -> Action | None:
        ref = self._actions.document(action_id)

        @firestore.transactional
        def apply(tx: firestore.Transaction) -> Action | None:
            snap = ref.get(transaction=tx)
            if not snap.exists:
                return None
            current = Action.model_validate(snap.to_dict())
            if current.status != expected_status:
                return None
            if expected_version is not None and current.version != expected_version:
                return None
            updated = current.model_copy(update=updates, deep=True)
            tx.set(ref, _doc(updated))
            return updated

        # On contention Firestore retries the function, which re-reads and re-checks.
        return apply(self._db.transaction())

    def list(self, owner_id: str, status: ActionStatus | None = None) -> list[Action]:
        query = self._actions.where(filter=FieldFilter("owner_id", "==", owner_id))
        if status is not None:
            query = query.where(filter=FieldFilter("status", "==", status.value))
        items = [Action.model_validate(d.to_dict()) for d in query.stream()]
        # Sorted here rather than with order_by, so no composite index is needed.
        return sorted(items, key=lambda a: a.created_at, reverse=True)

    def add_event(self, event: ActionEvent) -> None:
        self._events.document().set(_doc(event))


class FirestoreStudentRepo:
    def __init__(self, db: firestore.Client) -> None:
        self._students = db.collection("students")

    def list(self, owner_id: str) -> list[Student]:
        query = self._students.where(filter=FieldFilter("owner_id", "==", owner_id))
        return [Student.model_validate(d.to_dict()) for d in query.stream()]

    def get(self, student_id: str) -> Student | None:
        snap = self._students.document(student_id).get()
        return Student.model_validate(snap.to_dict()) if snap.exists else None

    def add(self, student: Student) -> None:
        self._students.document(student.id).set(_doc(student))


class FirestoreSessionRepo:
    def __init__(self, db: firestore.Client) -> None:
        self._sessions = db.collection("sessions")

    def get(self, session_id: str) -> Session | None:
        snap = self._sessions.document(session_id).get()
        return Session.model_validate(snap.to_dict()) if snap.exists else None

    def save(self, session: Session) -> None:
        self._sessions.document(session.id).set(_doc(session))

    def list(self, owner_id: str, batch_id: str | None = None) -> list[Session]:
        query = self._sessions.where(filter=FieldFilter("owner_id", "==", owner_id))
        if batch_id is not None:
            query = query.where(filter=FieldFilter("batch_id", "==", batch_id))
        items = [Session.model_validate(d.to_dict()) for d in query.stream()]
        return sorted(items, key=lambda s: s.starts_at, reverse=True)


class TokenCipher(Protocol):
    """Encrypts refresh tokens at rest. Prod: Cloud KMS (CLAUDE.md rule 6)."""

    def encrypt(self, plaintext: str) -> str: ...

    def decrypt(self, ciphertext: str) -> str: ...


class EmulatorOnlyPlainCipher:
    """No encryption. Allowed only against the local emulator (enforced in app.deps)."""

    name = "none-emulator"

    def encrypt(self, plaintext: str) -> str:
        return plaintext

    def decrypt(self, ciphertext: str) -> str:
        return ciphertext


class FirestoreTokenStore:
    """Implements providers.google_auth.TokenStore at `connections/{owner_id}_google`."""

    def __init__(self, db: firestore.Client, cipher: TokenCipher) -> None:
        self._connections = db.collection("connections")
        self._cipher = cipher

    def save(self, owner_id: str, token_json: str) -> None:
        self._connections.document(f"{owner_id}_google").set({
            "owner_id": owner_id,
            "provider": "google",
            "status": "connected",
            "encrypted_token": self._cipher.encrypt(token_json),
            "cipher": getattr(self._cipher, "name", type(self._cipher).__name__),
            "updated_at": utcnow(),
        })

    def load(self, owner_id: str) -> str | None:
        snap = self._connections.document(f"{owner_id}_google").get()
        if not snap.exists:
            return None
        return self._cipher.decrypt(snap.to_dict()["encrypted_token"])
