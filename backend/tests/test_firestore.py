"""Firestore repositories.

The guard tests always run. The repository tests need the emulator:
    ./scripts/firestore_emulator.sh            # in another terminal
    FIRESTORE_EMULATOR_HOST=localhost:8085 uv run pytest tests/test_firestore.py
Without FIRESTORE_EMULATOR_HOST they are skipped, so `uv run pytest` needs no network.
"""

from __future__ import annotations

import os
import threading
import uuid

import pytest

from app.config import Settings
from app.core.actions import ActionService, AlreadyHandled, StaleApproval
from app.core.models import Action, ActionStatus, ActionType, EmailPayload, Student, utcnow
from app.deps import build_container

OWNER = "samad"
EMULATOR = os.environ.get("FIRESTORE_EMULATOR_HOST")
needs_emulator = pytest.mark.skipif(not EMULATOR, reason="set FIRESTORE_EMULATOR_HOST")


def test_real_firestore_is_refused_until_tokens_are_encrypted(monkeypatch):
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    settings = Settings(_env_file=None, repo_backend="firestore", firestore_emulator_host="")
    with pytest.raises(NotImplementedError, match="KMS"):
        build_container(settings)


def test_unknown_backend_is_rejected():
    with pytest.raises(ValueError, match="unknown REPO_BACKEND"):
        build_container(Settings(_env_file=None, repo_backend="sqlite"))


# ---- emulator tests -------------------------------------------------------------------


@pytest.fixture
def db():
    from google.cloud import firestore

    # A fresh project id per test isolates data inside the one emulator.
    return firestore.Client(project=f"test-{uuid.uuid4().hex[:10]}")


def make_action(owner_id: str = OWNER) -> Action:
    payload = EmailPayload(to=["arif@example.com"], subject="Recap: vLLM's API", html="<p>Hi</p>",
                           template_id="session_recap", variables={"topics": ["RAG", "Chunking"]})
    return Action(owner_id=owner_id, type=ActionType.EMAIL, payload=payload,
                  content_hash=payload.content_hash())


@needs_emulator
def test_action_round_trip_keeps_types(db):
    from app.infra.firestore import FirestoreActionRepo

    repo = FirestoreActionRepo(db)
    action = make_action()
    repo.create(action)
    loaded = repo.get(action.id)
    assert loaded == action
    assert loaded.status is ActionStatus.PENDING_APPROVAL
    assert loaded.created_at.tzinfo is not None
    assert repo.get("act_missing") is None


@needs_emulator
def test_create_refuses_duplicate_id(db):
    from google.api_core.exceptions import AlreadyExists

    from app.infra.firestore import FirestoreActionRepo

    repo = FirestoreActionRepo(db)
    action = make_action()
    repo.create(action)
    with pytest.raises(AlreadyExists):
        repo.create(action)


@needs_emulator
def test_compare_and_set_checks_status_and_version(db):
    from app.infra.firestore import FirestoreActionRepo

    repo = FirestoreActionRepo(db)
    action = make_action()
    repo.create(action)
    approve = {"status": ActionStatus.APPROVED, "updated_at": utcnow()}
    assert repo.compare_and_set(action.id, ActionStatus.PENDING_APPROVAL, 2, approve) is None
    assert repo.compare_and_set(action.id, ActionStatus.APPROVED, 1, approve) is None
    updated = repo.compare_and_set(action.id, ActionStatus.PENDING_APPROVAL, 1, approve)
    assert updated is not None and updated.status is ActionStatus.APPROVED
    assert repo.get(action.id).status is ActionStatus.APPROVED
    assert repo.compare_and_set("act_missing", ActionStatus.PENDING_APPROVAL, None, approve) is None


@needs_emulator
def test_concurrent_approvals_win_exactly_once(db):
    from app.infra.firestore import FirestoreActionRepo

    repo = FirestoreActionRepo(db)
    action = make_action()
    repo.create(action)
    results: list[Action | None] = []

    def approve(actor: str) -> None:
        results.append(repo.compare_and_set(
            action.id, ActionStatus.PENDING_APPROVAL, 1,
            {"status": ActionStatus.APPROVED, "approved_by": actor, "updated_at": utcnow()},
        ))

    threads = [threading.Thread(target=approve, args=(f"tap-{i}",)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    winners = [r for r in results if r is not None]
    assert len(winners) == 1
    assert repo.get(action.id).approved_by == winners[0].approved_by


@needs_emulator
def test_list_filters_by_owner_and_status_newest_first(db):
    from app.infra.firestore import FirestoreActionRepo

    repo = FirestoreActionRepo(db)
    older, newer, other = make_action(), make_action(), make_action(owner_id="someone-else")
    for a in (older, newer, other):
        repo.create(a)
    repo.compare_and_set(older.id, ActionStatus.PENDING_APPROVAL, None,
                         {"status": ActionStatus.REJECTED})
    assert [a.id for a in repo.list(OWNER)] == [newer.id, older.id]
    assert [a.id for a in repo.list(OWNER, ActionStatus.PENDING_APPROVAL)] == [newer.id]


@needs_emulator
def test_full_gate_flow_on_firestore(db):
    from app.core.students import StudentService
    from app.core.templates import TemplateService
    from app.infra.firestore import FirestoreActionRepo, FirestoreStudentRepo
    from app.infra.memory import InMemoryEventBus
    from app.providers.fakes import FakeMailProvider

    students = FirestoreStudentRepo(db)
    students.add(Student(owner_id=OWNER, name="Arif", email="arif@example.com"))
    svc = ActionService(FirestoreActionRepo(db), FakeMailProvider(),
                        TemplateService(Settings(_env_file=None).templates_dir),
                        StudentService(students), InMemoryEventBus())
    action = svc.propose_email(OWNER, "followup_nudge", ["arif@example.com"],
                               {"student_name": "Arif", "topic": "vLLM's API"})
    edited = svc.edit(action.id, subject="Checking in", actor=OWNER)
    with pytest.raises(StaleApproval):
        svc.approve(action.id, 1, actor=OWNER)
    svc.approve(action.id, edited.version, actor=OWNER)
    assert svc.execute(action.id).status is ActionStatus.SENT
    with pytest.raises(AlreadyHandled):
        svc.approve(action.id, edited.version, actor=OWNER)


@needs_emulator
def test_students_are_scoped_by_owner(db):
    from app.infra.firestore import FirestoreStudentRepo

    repo = FirestoreStudentRepo(db)
    repo.add(Student(owner_id=OWNER, name="Arif", email="arif@example.com"))
    repo.add(Student(owner_id="someone-else", name="Ravi", email="ravi@example.com"))
    assert [s.name for s in repo.list(OWNER)] == ["Arif"]


@needs_emulator
def test_token_store_round_trip_through_cipher(db):
    from app.infra.firestore import FirestoreTokenStore

    class Reverse:
        name = "test-reverse"

        def encrypt(self, plaintext: str) -> str:
            return plaintext[::-1]

        def decrypt(self, ciphertext: str) -> str:
            return ciphertext[::-1]

    store = FirestoreTokenStore(db, Reverse())
    assert store.load(OWNER) is None
    store.save(OWNER, '{"refresh_token": "abc"}')
    assert store.load(OWNER) == '{"refresh_token": "abc"}'
    raw = db.collection("connections").document(f"{OWNER}_google").get().to_dict()
    assert raw["encrypted_token"] == '}"cba" :"nekot_hserfer"{'
    assert raw["owner_id"] == OWNER and raw["cipher"] == "test-reverse"


@needs_emulator
def test_student_get_and_upsert(db):
    from app.infra.firestore import FirestoreStudentRepo

    repo = FirestoreStudentRepo(db)
    s = Student(owner_id=OWNER, name="Arif", email="arif@example.com")
    repo.add(s)
    repo.add(s.model_copy(update={"active": False}))
    assert repo.get(s.id).active is False
    assert repo.get("stu_missing") is None
    assert len(repo.list(OWNER)) == 1


@needs_emulator
def test_session_repo_round_trip_and_list(db):
    from datetime import timedelta

    from app.core.models import Session
    from app.infra.firestore import FirestoreSessionRepo

    repo = FirestoreSessionRepo(db)
    t0 = utcnow()
    first = Session(owner_id=OWNER, batch_id="weekend", starts_at=t0,
                    topics_covered=["RAG"], student_notes={"stu_1": "vectors"})
    second = Session(owner_id=OWNER, batch_id="weekend", starts_at=t0 + timedelta(days=7))
    other = Session(owner_id=OWNER, batch_id="1on1", starts_at=t0 + timedelta(days=1))
    for s in (first, second, other):
        repo.save(s)
    assert repo.get(first.id) == first
    assert [s.id for s in repo.list(OWNER, "weekend")] == [second.id, first.id]
    assert [s.id for s in repo.list(OWNER)] == [second.id, other.id, first.id]
    repo.save(first.model_copy(update={"notes": "quiz"}))
    assert repo.get(first.id).notes == "quiz"


@needs_emulator
def test_event_action_round_trip(db):
    from datetime import timedelta

    from app.core.models import EventPayload
    from app.infra.firestore import FirestoreActionRepo

    repo = FirestoreActionRepo(db)
    start = utcnow()
    payload = EventPayload(to=["arif@example.com"], subject="Session 5", html="<p>x</p>",
                           starts_at=start, ends_at=start + timedelta(hours=1),
                           timezone="Asia/Kolkata")
    action = Action(owner_id=OWNER, type=ActionType.CALENDAR_EVENT, payload=payload,
                    content_hash=payload.content_hash())
    repo.create(action)
    loaded = repo.get(action.id)
    assert isinstance(loaded.payload, EventPayload) and loaded == action
