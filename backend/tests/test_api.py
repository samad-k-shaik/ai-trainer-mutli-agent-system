from fastapi.testclient import TestClient

from app.config import Settings
from app.deps import build_container, get_container
from app.main import app


def client():
    # Ignore the developer's .env: tests always use fakes, never real Google APIs.
    settings = Settings(_env_file=None, mail_backend="fake", repo_backend="memory")
    container = build_container(settings)
    app.dependency_overrides[get_container] = lambda: container
    return TestClient(app)


def test_propose_approve_send_over_http():
    c = client()
    r = c.post("/commands/propose-email", json={
        "template_id": "followup_nudge",
        "to": ["narendra@example.com"],
        "variables": {"student_name": "Narendra", "topic": "Doc AI RAG project"},
    })
    assert r.status_code == 200, r.text
    action = r.json()
    assert action["status"] == "pending_approval"

    pending = c.get("/actions", params={"status": "pending_approval"}).json()
    assert [a["id"] for a in pending] == [action["id"]]

    r = c.post(f"/actions/{action['id']}/approve", json={"version": action["version"]})
    assert r.status_code == 200 and r.json()["status"] == "sent"

    r = c.post(f"/actions/{action['id']}/approve", json={"version": action["version"]})
    assert r.status_code == 409


def test_templates_and_students_listed():
    c = client()
    templates = {t["id"]: t for t in c.get("/templates").json()}
    assert set(templates) >= {"session_invite", "session_recap"}
    assert templates["session_recap"]["lists"] == ["topics", "next_steps", "resources"]
    assert templates["session_recap"]["links"] == ["resources"]
    assert templates["session_invite"]["lists"] == []
    assert any(s["name"] == "Arif" for s in c.get("/students").json())
