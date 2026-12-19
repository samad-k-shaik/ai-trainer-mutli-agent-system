"""Session memory: what each class covered, so prep and recaps know what a batch has learned."""

from __future__ import annotations

from datetime import datetime

from app.core.models import Session, utcnow
from app.core.ports import SessionRepo
from app.core.students import StudentService


class SessionError(ValueError):
    pass


class SessionNotFound(SessionError):
    pass


class SessionService:
    def __init__(self, repo: SessionRepo, students: StudentService):
        self._repo = repo
        self._students = students

    def record(
        self,
        owner_id: str,
        batch_id: str,
        starts_at: datetime,
        *,
        title: str = "",
        topics_covered: list[str] | None = None,
        notes: str = "",
        student_notes: dict[str, str] | None = None,
    ) -> Session:
        batch = batch_id.strip()
        if not batch:
            raise SessionError("batch is required")
        if starts_at.tzinfo is None:
            raise SessionError("starts_at needs a timezone")
        session = Session(
            owner_id=owner_id,
            batch_id=batch,
            starts_at=starts_at,
            title=title.strip(),
            topics_covered=_topics(topics_covered or []),
            notes=notes.strip(),
            student_notes=self._student_notes(owner_id, student_notes or {}),
        )
        self._repo.save(session)
        return session

    def update(
        self,
        owner_id: str,
        session_id: str,
        *,
        title: str | None = None,
        topics_covered: list[str] | None = None,
        notes: str | None = None,
        student_notes: dict[str, str] | None = None,
    ) -> Session:
        """Fields left as None stay unchanged."""
        current = self.get(owner_id, session_id)
        changes: dict[str, object] = {"updated_at": utcnow()}
        if title is not None:
            changes["title"] = title.strip()
        if topics_covered is not None:
            changes["topics_covered"] = _topics(topics_covered)
        if notes is not None:
            changes["notes"] = notes.strip()
        if student_notes is not None:
            changes["student_notes"] = self._student_notes(owner_id, student_notes)
        updated = current.model_copy(update=changes)
        self._repo.save(updated)
        return updated

    def get(self, owner_id: str, session_id: str) -> Session:
        session = self._repo.get(session_id)
        if session is None or session.owner_id != owner_id:
            raise SessionNotFound(session_id)
        return session

    def list(self, owner_id: str, batch_id: str | None = None, limit: int = 50) -> list[Session]:
        return self._repo.list(owner_id, batch_id)[:limit]

    def topics_taught(self, owner_id: str, batch_id: str) -> list[str]:
        """Every topic a batch has covered, oldest first, without repeats."""
        seen: dict[str, None] = {}
        for session in reversed(self._repo.list(owner_id, batch_id)):
            for topic in session.topics_covered:
                seen.setdefault(topic, None)
        return list(seen)

    def _student_notes(self, owner_id: str, notes: dict[str, str]) -> dict[str, str]:
        cleaned = {sid: text.strip() for sid, text in notes.items() if text.strip()}
        for sid in cleaned:
            self._students.get(owner_id, sid)  # raises StudentNotFound for unknown students
        return cleaned


def _topics(topics: list[str]) -> list[str]:
    out: dict[str, None] = {}
    for t in topics:
        topic = " ".join(t.split())
        if topic:
            out.setdefault(topic, None)
    return list(out)
