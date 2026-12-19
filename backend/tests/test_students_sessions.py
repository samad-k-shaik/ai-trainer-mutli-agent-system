from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.actions import ActionService, RecipientNotAllowed
from app.core.sessions import SessionError, SessionNotFound, SessionService
from app.core.students import DuplicateEmail, StudentError, StudentNotFound, StudentService
from app.core.templates import TemplateService
from app.deps import build_container, get_container
from app.infra.memory import (
    InMemoryActionRepo,
    InMemoryEventBus,
    InMemorySessionRepo,
    InMemoryStudentRepo,
)
from app.main import app
from app.providers.fakes import FakeMailProvider

OWNER = "samad"
T0 = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


def services():
    students = StudentService(InMemoryStudentRepo())
    return students, SessionService(InMemorySessionRepo(), students)


# ---- students ---------------------------------------------------------------------------


def test_add_student_normalises_and_rejects_duplicates():
    students, _ = services()
    s = students.add(OWNER, "  Arif   Khan ", " Arif@Example.COM ", " weekend ")
    assert (s.name, s.email, s.batch_id) == ("Arif Khan", "arif@example.com", "weekend")
    with pytest.raises(DuplicateEmail):
        students.add(OWNER, "Someone", "ARIF@example.com")
    students.add("other-trainer", "Arif", "arif@example.com")  # other owners are separate


@pytest.mark.parametrize("name,email", [("", "a@b.co"), ("Arif", "not-an-email"),
                                        ("Arif", "a@b"), ("Arif", "a b@c.co")])
def test_add_student_validates(name, email):
    students, _ = services()
    with pytest.raises(StudentError):
        students.add(OWNER, name, email)


def test_update_student_fields_and_owner_scope():
    students, _ = services()
    s = students.add(OWNER, "Arif", "arif@example.com", "weekend")
    other = students.add(OWNER, "Ananda", "ananda@example.com")
    updated = students.update(OWNER, s.id, name="Arif K", batch_id="")
    assert (updated.name, updated.batch_id, updated.email) == ("Arif K", None, "arif@example.com")
    with pytest.raises(DuplicateEmail):
        students.update(OWNER, s.id, email="ananda@example.com")
    assert students.update(OWNER, other.id, email="ANANDA@example.com").email == "ananda@example.com"
    with pytest.raises(StudentNotFound):
        students.update("other-trainer", s.id, name="x")


def test_inactive_students_are_hidden_and_cannot_be_emailed():
    students, _ = services()
    s = students.add(OWNER, "Arif", "arif@example.com")
    students.update(OWNER, s.id, active=False)
    assert students.find(OWNER) == []
    assert [x.id for x in students.find(OWNER, include_inactive=True)] == [s.id]
    assert students.known_emails(OWNER) == set()
    actions = ActionService(InMemoryActionRepo(), FakeMailProvider(),
                            TemplateService(Settings(_env_file=None).templates_dir), students,
                            InMemoryEventBus())
    with pytest.raises(RecipientNotAllowed):
        actions.propose_email(OWNER, "followup_nudge", ["arif@example.com"],
                              {"student_name": "Arif", "topic": "RAG"})


# ---- sessions ---------------------------------------------------------------------------


def test_record_session_cleans_input_and_checks_students():
    students, sessions = services()
    arif = students.add(OWNER, "Arif", "arif@example.com", "weekend")
    s = sessions.record(OWNER, " weekend ", T0, title=" Session 5 ",
                        topics_covered=["Chunking", " chunking ", "Chunking", "  Embeddings ", ""],
                        notes=" good pace ", student_notes={arif.id: " struggled with vectors ",
                                                            "stu_x": "   "})
    assert s.batch_id == "weekend" and s.title == "Session 5"
    assert s.topics_covered == ["Chunking", "chunking", "Embeddings"]
    assert s.student_notes == {arif.id: "struggled with vectors"}
    with pytest.raises(StudentNotFound):
        sessions.record(OWNER, "weekend", T0, student_notes={"stu_unknown": "note"})
    with pytest.raises(SessionError):
        sessions.record(OWNER, "  ", T0)
    with pytest.raises(SessionError):
        sessions.record(OWNER, "weekend", datetime(2026, 12, 20, 10, 0))


def test_list_newest_first_by_batch_and_topics_taught():
    _, sessions = services()
    sessions.record(OWNER, "weekend", T0, topics_covered=["RAG basics", "Chunking"])
    sessions.record(OWNER, "weekend", T0 + timedelta(days=7),
                    topics_covered=["Chunking", "Embeddings"])
    sessions.record(OWNER, "narendra-1on1", T0 + timedelta(days=1), topics_covered=["Doc AI"])
    sessions.record("other-trainer", "weekend", T0, topics_covered=["Secret"])
    weekend = sessions.list(OWNER, "weekend")
    assert [s.starts_at for s in weekend] == [T0 + timedelta(days=7), T0]
    assert len(sessions.list(OWNER)) == 3
    assert sessions.topics_taught(OWNER, "weekend") == ["RAG basics", "Chunking", "Embeddings"]


def test_update_session_and_owner_scope():
    _, sessions = services()
    s = sessions.record(OWNER, "weekend", T0, title="Session 5", topics_covered=["RAG"])
    updated = sessions.update(OWNER, s.id, notes="add a quiz next time")
    assert (updated.title, updated.topics_covered, updated.notes) == (
        "Session 5", ["RAG"], "add a quiz next time")
    assert updated.updated_at >= s.updated_at
    with pytest.raises(SessionNotFound):
        sessions.update("other-trainer", s.id, notes="x")


# ---- HTTP -------------------------------------------------------------------------------


@pytest.fixture
def client():
    container = build_container(Settings(_env_file=None, mail_backend="fake",
                                         repo_backend="memory"))
    app.dependency_overrides[get_container] = lambda: container
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_students_http(client):
    r = client.post("/students", json={"name": "Ravi", "email": "Ravi@Example.com",
                                       "batch_id": "weekend"})
    assert r.status_code == 201, r.text
    ravi = r.json()
    assert ravi["email"] == "ravi@example.com"
    assert client.post("/students", json={"name": "R", "email": "ravi@example.com"}).status_code == 409
    assert client.post("/students", json={"name": "R", "email": "nope"}).status_code == 422
    r = client.patch(f"/students/{ravi['id']}", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    assert all(s["id"] != ravi["id"] for s in client.get("/students").json())
    everyone = client.get("/students", params={"include_inactive": True}).json()
    assert any(s["id"] == ravi["id"] for s in everyone)
    assert client.patch("/students/stu_missing", json={"name": "x"}).status_code == 404


def test_sessions_http(client):
    arif = next(s for s in client.get("/students").json() if s["name"] == "Arif")
    r = client.post("/sessions", json={
        "batch_id": "weekend", "starts_at": "2026-12-20T10:00:00+05:30", "title": "Session 5",
        "topics_covered": ["Chunking", "Embeddings"], "student_notes": {arif["id"]: "vectors"},
    })
    assert r.status_code == 201, r.text
    session = r.json()
    assert client.get("/sessions", params={"batch_id": "weekend"}).json()[0]["id"] == session["id"]
    r = client.patch(f"/sessions/{session['id']}", json={"notes": "quiz next time"})
    assert r.status_code == 200 and r.json()["notes"] == "quiz next time"
    bad = client.post("/sessions", json={"batch_id": "weekend",
                                         "starts_at": "2026-12-20T10:00:00+05:30",
                                         "student_notes": {"stu_missing": "x"}})
    assert bad.status_code == 422
    naive = client.post("/sessions", json={"batch_id": "weekend",
                                           "starts_at": "2026-12-20T10:00:00"})
    assert naive.status_code == 422
    assert client.patch("/sessions/ses_missing", json={"notes": "x"}).status_code == 404
