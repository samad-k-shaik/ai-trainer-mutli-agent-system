"""Composition root: the one place that wires ports to implementations."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from app.config import Settings, get_settings
from app.core.actions import ActionService
from app.core.models import Student
from app.core.ports import (
    ActionRepo,
    LinkChecker,
    SearchResult,
    SessionRepo,
    StudentRepo,
    VideoSearcher,
)
from app.core.research import ResearchService
from app.core.sessions import SessionService
from app.core.slides import SlidesService
from app.core.students import StudentService
from app.core.templates import TemplateService
from app.core.videos import VideoService
from app.infra.memory import (
    InMemoryActionRepo,
    InMemoryEventBus,
    InMemorySessionRepo,
    InMemoryStudentRepo,
)
from app.providers.fakes import FakeCalendarProvider, FakeMailProvider, FakeSlidesProvider
from app.providers.google_auth import GoogleAuth, InMemoryTokenStore, TokenStore


@dataclass
class Container:
    settings: Settings
    actions: ActionService
    students: StudentService
    sessions: SessionService
    research: ResearchService
    videos: VideoService
    slides: SlidesService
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


def _firestore_repos(s: Settings) -> tuple[ActionRepo, StudentRepo, SessionRepo, TokenStore]:
    if not s.firestore_emulator_host:
        raise NotImplementedError(
            "REPO_BACKEND=firestore needs the local emulator until refresh tokens are "
            "KMS-encrypted (CLAUDE.md rule 6, before the first deploy). Run "
            "scripts/firestore_emulator.sh and set FIRESTORE_EMULATOR_HOST=localhost:8085."
        )
    from google.cloud import firestore

    from app.infra.firestore import (
        EmulatorOnlyPlainCipher,
        FirestoreActionRepo,
        FirestoreSessionRepo,
        FirestoreStudentRepo,
        FirestoreTokenStore,
    )

    # The Firestore client only switches to the emulator through this environment variable.
    os.environ["FIRESTORE_EMULATOR_HOST"] = s.firestore_emulator_host
    db = firestore.Client(project=s.google_cloud_project or "demo-training-agent",
                          database=s.firestore_database)
    students = FirestoreStudentRepo(db)
    if not students.list(s.owner_id):  # emulator only: start with the sample students
        for student in seed_students(s.owner_id):
            students.add(student)
    return (FirestoreActionRepo(db), students, FirestoreSessionRepo(db),
            FirestoreTokenStore(db, EmulatorOnlyPlainCipher()))


def build_container(settings: Settings | None = None, *, links: LinkChecker | None = None,
                    video_searcher: VideoSearcher | None = None) -> Container:
    s = settings or get_settings()
    if s.repo_backend == "firestore":
        action_repo, student_repo, session_repo, token_store = _firestore_repos(s)
    elif s.repo_backend == "memory":
        action_repo = InMemoryActionRepo()
        student_repo = InMemoryStudentRepo(seed_students(s.owner_id))
        session_repo = InMemorySessionRepo()
        token_store = InMemoryTokenStore()
    else:
        raise ValueError(f"unknown REPO_BACKEND: {s.repo_backend!r} (memory | firestore)")
    auth = GoogleAuth(s, token_store)
    if s.mail_backend == "gmail":  # real Google: Gmail, Calendar and Slides on one connection
        from app.providers.gcal import GoogleCalendarProvider
        from app.providers.gmail import GmailProvider
        from app.providers.gslides import GoogleSlidesProvider

        mail, calendar, slides_provider = (GmailProvider(auth), GoogleCalendarProvider(auth),
                                           GoogleSlidesProvider(auth))
    else:
        mail, calendar, slides_provider = (FakeMailProvider(), FakeCalendarProvider(),
                                           FakeSlidesProvider())
    bus = InMemoryEventBus()
    templates = TemplateService(s.templates_dir)
    students = StudentService(student_repo)
    sessions = SessionService(session_repo, students)
    if links is None:
        from app.providers.links import HttpLinkChecker

        links = HttpLinkChecker()
    research = ResearchService(_LazyWebSearcher(s), links)
    if video_searcher is None:
        from app.providers.youtube import YouTubeVideoSearcher

        video_searcher = YouTubeVideoSearcher(s.youtube_api_key)
    videos = VideoService(video_searcher)
    actions = ActionService(action_repo, mail, templates, students, bus, links=links,
                            calendar=calendar, slides=slides_provider)
    slides = SlidesService(slides_provider, actions)
    return Container(s, actions, students, sessions, research, videos, slides, templates, auth,
                     bus)


class GeminiSearcherLike(Protocol):
    def search(self, question: str) -> SearchResult: ...


class _LazyWebSearcher:
    """Builds the Gemini client on first use, so tests and startup need no Google auth."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._impl: GeminiSearcherLike | None = None

    def search(self, question: str) -> SearchResult:
        if self._impl is None:
            from app.agent.vertex import configure_vertex
            from app.providers.gemini_search import GeminiWebSearcher

            configure_vertex(self._settings)
            self._impl = GeminiWebSearcher(self._settings)
        return self._impl.search(question)


@lru_cache
def get_container() -> Container:
    return build_container()
