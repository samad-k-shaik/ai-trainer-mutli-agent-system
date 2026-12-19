from __future__ import annotations

from app.core.models import Student
from app.core.ports import StudentRepo


class StudentService:
    def __init__(self, repo: StudentRepo):
        self._repo = repo

    def find(self, owner_id: str, query: str = "") -> list[Student]:
        q = query.lower().strip()
        students = [s for s in self._repo.list(owner_id) if s.active]
        if not q:
            return students
        return [s for s in students if q in s.name.lower() or q in s.email.lower()]

    def known_emails(self, owner_id: str) -> set[str]:
        return {s.email.lower() for s in self._repo.list(owner_id)}
