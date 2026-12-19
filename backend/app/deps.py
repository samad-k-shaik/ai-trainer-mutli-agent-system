"""Composition root: the one place that wires ports to implementations."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.config import Settings, get_settings
from app.core.actions import ActionService
from app.core.models import Student
from app.core.students import StudentService
from app.core.templates import TemplateService
from app.infra.memory import InMemoryActionRepo, InMemoryEventBus, InMemoryStudentRepo
from app.providers.fakes import FakeMailProvider
from app.providers.google_auth import GoogleAuth, InMemoryTokenStore


@dataclass
class Container:
    settings: Settings
    actions: ActionService
    students: StudentService
    templates: TemplateService
    auth: GoogleAuth
    bus: InMemoryEventBus


def seed_students(owner_id: str) -> list[Student]:
    """Dev-only sample data. Replace emails with real ones in Firestore, never in code."""
    return [
        Student(owner_id=owner_id, name="Arif", email="arif@example.com", batch_id="weekend"),
        Student(owner_id=owner_id, name="Ananda Narasimha", email="ananda@example.com",
                batch_id="weekend"),
        Student(owner_id=owner_id, name="Narendra", email="narendra@example.com",
                batch_id="narendra-1on1"),
    ]


def build_container(settings: Settings | None = None) -> Container:
    s = settings or get_settings()
    auth = GoogleAuth(s, InMemoryTokenStore())
    if s.repo_backend != "memory":
        raise NotImplementedError("Firestore repos: Phase 1 task (app/infra/firestore.py)")
    action_repo = InMemoryActionRepo()
    student_repo = InMemoryStudentRepo(seed_students(s.owner_id))
    if s.mail_backend == "gmail":
        from app.providers.gmail import GmailProvider

        mail = GmailProvider(auth)
    else:
        mail = FakeMailProvider()
    bus = InMemoryEventBus()
    templates = TemplateService(s.templates_dir)
    students = StudentService(student_repo)
    actions = ActionService(action_repo, mail, templates, students, bus)
    return Container(s, actions, students, templates, auth, bus)


@lru_cache
def get_container() -> Container:
    return build_container()
