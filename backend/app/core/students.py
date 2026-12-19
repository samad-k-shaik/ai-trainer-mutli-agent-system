from __future__ import annotations

import re

from app.core.models import Student
from app.core.ports import StudentRepo

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class StudentError(ValueError):
    pass


class StudentNotFound(StudentError):
    pass


class DuplicateEmail(StudentError):
    pass


class StudentService:
    def __init__(self, repo: StudentRepo):
        self._repo = repo

    def find(self, owner_id: str, query: str = "", *, include_inactive: bool = False
             ) -> list[Student]:
        q = query.lower().strip()
        students = [s for s in self._repo.list(owner_id) if include_inactive or s.active]
        if q:
            students = [s for s in students if q in s.name.lower() or q in s.email.lower()]
        return sorted(students, key=lambda s: s.name.lower())

    def known_emails(self, owner_id: str) -> set[str]:
        """The recipient allowlist: active students only."""
        return {s.email.lower() for s in self._repo.list(owner_id) if s.active}

    def get(self, owner_id: str, student_id: str) -> Student:
        student = self._repo.get(student_id)
        if student is None or student.owner_id != owner_id:
            raise StudentNotFound(student_id)
        return student

    def add(self, owner_id: str, name: str, email: str, batch_id: str | None = None) -> Student:
        student = Student(owner_id=owner_id, name=_name(name), email=_email(email),
                          batch_id=_batch(batch_id))
        self._check_unique(owner_id, student.email, except_id=None)
        self._repo.add(student)
        return student

    def update(
        self,
        owner_id: str,
        student_id: str,
        *,
        name: str | None = None,
        email: str | None = None,
        batch_id: str | None = None,
        active: bool | None = None,
    ) -> Student:
        """Fields left as None stay unchanged. An empty batch_id clears the batch."""
        current = self.get(owner_id, student_id)
        changes: dict[str, object] = {}
        if name is not None:
            changes["name"] = _name(name)
        if email is not None:
            changes["email"] = _email(email)
            self._check_unique(owner_id, str(changes["email"]), except_id=student_id)
        if batch_id is not None:
            changes["batch_id"] = _batch(batch_id)
        if active is not None:
            changes["active"] = active
        updated = current.model_copy(update=changes)
        self._repo.add(updated)
        return updated

    def _check_unique(self, owner_id: str, email: str, *, except_id: str | None) -> None:
        for s in self._repo.list(owner_id):
            if s.email.lower() == email and s.id != except_id:
                raise DuplicateEmail(f"{email} already belongs to {s.name}")


def _name(value: str) -> str:
    name = " ".join(value.split())
    if not name:
        raise StudentError("name is required")
    return name


def _email(value: str) -> str:
    email = value.strip().lower()
    if not _EMAIL.match(email):
        raise StudentError(f"not a valid email address: {value!r}")
    return email


def _batch(value: str | None) -> str | None:
    batch = (value or "").strip()
    return batch or None

