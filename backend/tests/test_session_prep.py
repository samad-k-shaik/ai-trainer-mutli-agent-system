from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent import tools
from app.config import Settings
from app.core.actions import ActionService, InvalidEvent, NotEditable, RecipientNotAllowed
from app.core.models import Action, ActionStatus, DeckOutline, EmailPayload, EventPayload
from app.core.slides import SlidesService
from app.core.students import StudentService
from app.core.templates import TemplateService
from app.deps import build_container, get_container
from app.infra.memory import InMemoryActionRepo, InMemoryEventBus, InMemoryStudentRepo
from app.main import app
from app.providers.fakes import FakeCalendarProvider, FakeMailProvider, FakeSlidesProvider
from app.providers.gcal import event_body, event_ref
from app.providers.google_auth import SCOPES, GoogleAuth, InMemoryTokenStore
from app.providers.gslides import (
    content_requests,
    cover_placeholder_requests,
    find_layout_id,
    notes_requests,
    slide_id,
)

OWNER = "samad"
IST = ZoneInfo("Asia/Kolkata")
START = datetime(2026, 12, 27, 10, 0, tzinfo=IST)


def make(fail_creates: int = 0):
    students = StudentService(InMemoryStudentRepo())
    students.add(OWNER, "Arif", "arif@example.com", "weekend")
    students.add(OWNER, "Ananda", "ananda@example.com", "weekend")
    calendar, slides = FakeCalendarProvider(fail_creates), FakeSlidesProvider()
    mail = FakeMailProvider()
    svc = ActionService(InMemoryActionRepo(), mail,
                        TemplateService(Settings(_env_file=None).templates_dir), students,
                        InMemoryEventBus(), calendar=calendar, slides=slides)
    return svc, calendar, slides, mail


def event(svc, **kw):
    args = {"title": "Session 5: RAG", "starts_at": START, "ends_at": START + timedelta(hours=1),
            "attendees": ["arif@example.com", "Ananda@example.com"], "timezone": "Asia/Kolkata",
            "description": "Chunking <and> embeddings"}
    args.update(kw)
    return svc.propose_event(OWNER, args.pop("title"), args.pop("starts_at"),
                             args.pop("ends_at"), args.pop("attendees"), **args)


OUTLINE = {"title": "  Session 5:   RAG ", "subtitle": "Weekend batch",
           "slides": [{"title": "Why RAG", "bullets": ["Fresh data", "  ", "Fewer  hallucinations"],
                       "notes": "Start with the library example."},
                      {"title": "Chunking", "bullets": []}]}


# ---- payloads -----------------------------------------------------------------------------


def test_actions_saved_before_kinds_existed_still_load_as_email():
    old = {"owner_id": OWNER, "type": "email",
           "payload": {"to": ["a@b.co"], "subject": "s", "html": "h", "template_id": "t"}}
    assert isinstance(Action.model_validate(old).payload, EmailPayload)


# ---- calendar invites ---------------------------------------------------------------------


def test_propose_event_parks_without_touching_calendar():
    svc, calendar, _, _ = make()
    a = event(svc)
    assert a.status == ActionStatus.PENDING_APPROVAL and a.type == "calendar_event"
    assert isinstance(a.payload, EventPayload)
    assert a.payload.to == ["arif@example.com", "ananda@example.com"]
    assert "Chunking &lt;and&gt; embeddings" in a.payload.html
    assert calendar.create_calls == 0


@pytest.mark.parametrize("kw,error", [
    ({"ends_at": START}, InvalidEvent),
    ({"ends_at": START + timedelta(hours=9)}, InvalidEvent),
    ({"starts_at": datetime(2026, 12, 27, 10)}, InvalidEvent),
    ({"title": "   "}, InvalidEvent),
    ({"attendees": ["stranger@example.com"]}, RecipientNotAllowed),
    ({"attendees": []}, RecipientNotAllowed),
])
def test_propose_event_validates(kw, error):
    svc, *_ = make()
    with pytest.raises(error):
        event(svc, **kw)


def test_typed_address_is_allowed_for_invites():
    svc, *_ = make()
    a = event(svc, attendees=["guest@gmail.com"], allowed_extra={"guest@gmail.com"})
    assert a.payload.to == ["guest@gmail.com"]


def test_approved_invite_is_created_once_with_meet():
    svc, calendar, _, _ = make()
    a = event(svc)
    svc.approve(a.id, a.version, actor=OWNER)
    done = svc.execute(a.id)
    assert done.status == ActionStatus.SENT
    assert done.provider_refs.event_id == "ta" + a.id.removeprefix("act_")
    assert done.provider_refs.meet_link == "https://meet.example/abc-defg-hij"
    assert svc.execute(a.id).status == ActionStatus.SENT  # second run is a no-op
    assert calendar.create_calls == 1 and len(calendar.events) == 1


def test_failed_invite_retries_with_the_same_event_id():
    svc, calendar, _, _ = make(fail_creates=1)
    a = event(svc)
    svc.approve(a.id, a.version, actor=OWNER)
    assert svc.execute(a.id).status == ActionStatus.FAILED
    assert svc.execute(a.id).status == ActionStatus.SENT
    assert list(calendar.events) == ["ta" + a.id.removeprefix("act_")]


def test_invites_cannot_be_edited_and_reject_cleanly():
    svc, _, _, mail = make()
    a = event(svc)
    with pytest.raises(NotEditable):
        svc.edit(a.id, subject="x", actor=OWNER)
    assert svc.reject(a.id, actor=OWNER).status == ActionStatus.REJECTED
    assert mail.deleted == []


# ---- slides ---------------------------------------------------------------------------------


def test_build_deck_cleans_outline_and_stays_private():
    svc, _, slides, _ = make()
    built = SlidesService(slides, svc).build(OWNER, OUTLINE)
    assert built.share_action_id is None
    deck = slides.decks[built.deck.deck_id]
    assert deck.title == "Session 5: RAG"
    assert deck.slides[0].bullets == ["Fresh data", "Fewer hallucinations"]
    assert slides.shared == [] and svc.list(OWNER) == []


def test_sharing_a_deck_needs_approval():
    svc, _, slides, _ = make()
    built = SlidesService(slides, svc).build(OWNER, OUTLINE, share_with=["arif@example.com"])
    share = svc.get(built.share_action_id)
    assert share.type == "share_deck" and share.status == ActionStatus.PENDING_APPROVAL
    assert slides.shared == []
    svc.approve(share.id, share.version, actor=OWNER)
    assert svc.execute(share.id).status == ActionStatus.SENT
    assert slides.shared == [(built.deck.deck_id, ["arif@example.com"])]


def test_unknown_share_recipient_is_refused_before_any_deck_exists():
    svc, _, slides, _ = make()
    with pytest.raises(RecipientNotAllowed):
        SlidesService(slides, svc).build(OWNER, OUTLINE, share_with=["stranger@example.com"])
    assert slides.decks == {}


@pytest.mark.parametrize("bad", [
    {"title": "x", "slides": []},
    {"title": "", "slides": [{"title": "a"}]},
    {"title": "x", "slides": [{"title": "a", "bullets": ["b"] * 9}]},
    {"title": "x", "slides": [{"title": "a"}] * 31},
])
def test_outline_limits(bad):
    with pytest.raises(ValidationError):
        DeckOutline.model_validate(bad)


# ---- Google request builders ------------------------------------------------------------------


def test_calendar_event_body_and_ref():
    svc, *_ = make()
    p = event(svc).payload
    body = event_body("ta123abc", p)
    assert body["id"] == "ta123abc" and body["start"]["timeZone"] == "Asia/Kolkata"
    assert body["start"]["dateTime"] == "2026-12-27T10:00:00+05:30"
    assert [a["email"] for a in body["attendees"]] == p.to
    assert body["conferenceData"]["createRequest"]["requestId"] == "ta123abc"
    assert "conferenceData" not in event_body("x", p.model_copy(update={"add_meet": False}))
    ref = event_ref({"id": "e1", "htmlLink": "https://cal/e1", "conferenceData": {
        "entryPoints": [{"entryPointType": "phone", "uri": "tel:1"},
                        {"entryPointType": "video", "uri": "https://meet.google.com/x"}]}})
    assert (ref.html_link, ref.meet_link) == ("https://cal/e1", "https://meet.google.com/x")


def test_slides_requests():
    outline = DeckOutline.model_validate({**OUTLINE, "title": "Session 5"})
    reqs = content_requests(outline, "layout_1")
    assert reqs[0]["replaceAllText"]["replaceText"] == "Session 5"
    creates = [r["createSlide"] for r in reqs if "createSlide" in r]
    assert [c["objectId"] for c in creates] == [slide_id(0), slide_id(1)]
    assert creates[0]["insertionIndex"] == 1
    assert creates[0]["slideLayoutReference"] == {"layoutId": "layout_1"}
    inserts = [r["insertText"] for r in reqs if "insertText" in r]
    assert {"objectId": f"{slide_id(1)}_t", "text": "Chunking"} in inserts
    assert not any(i["objectId"] == f"{slide_id(1)}_b" for i in inserts)  # no empty body
    assert content_requests(outline, None)[2]["createSlide"]["slideLayoutReference"] == {
        "predefinedLayout": "TITLE_AND_BODY"}
    presentation = {"slides": [{"objectId": slide_id(0), "slideProperties": {"notesPage": {
        "notesProperties": {"speakerNotesObjectId": "n0"}}}}]}
    assert notes_requests(presentation, outline) == [
        {"insertText": {"objectId": "n0", "text": "Start with the library example."}}]
    assert find_layout_id({"layouts": [{"objectId": "L1", "layoutProperties": {"name": "TITLE"}},
                                       {"objectId": "L2", "layoutProperties": {
                                           "name": "TITLE_AND_BODY"}}]}) == "L2"
    cover = {"slides": [{"pageElements": [
        {"objectId": "t", "shape": {"placeholder": {"type": "CENTERED_TITLE"}}},
        {"objectId": "s", "shape": {"placeholder": {"type": "SUBTITLE"}}}]}]}
    assert [r["insertText"]["text"] for r in cover_placeholder_requests(cover)] == [
        "{{title}}", "{{subtitle}}"]


def test_connect_google_asks_for_calendar_and_slides():
    assert {"https://www.googleapis.com/auth/calendar.events",
            "https://www.googleapis.com/auth/presentations",
            "https://www.googleapis.com/auth/drive.file"} <= set(SCOPES)
    auth = GoogleAuth(Settings(_env_file=None, google_oauth_client_id="cid"), InMemoryTokenStore())
    url = auth.start(OWNER)
    assert "calendar.events" in url and "presentations" in url and "drive.file" in url


# ---- tools and API ------------------------------------------------------------------------------


@pytest.fixture
def c(monkeypatch):
    container = build_container(Settings(_env_file=None, mail_backend="fake",
                                         repo_backend="memory"))
    monkeypatch.setattr(tools, "get_container", lambda: container)
    return container


def ctx(text=""):
    return SimpleNamespace(state={"command_text": text, "command_id": "cmd_1"})


def test_propose_event_tool_uses_my_timezone(c):
    out = tools.propose_event("Session 5", "2026-12-27T10:00", 90, ["arif@example.com"],
                              "RAG", ctx())
    assert out["status"] == "pending_approval"
    p = c.actions.get(out["action_id"]).payload
    assert p.starts_at.astimezone(UTC) == datetime(2026, 12, 27, 4, 30, tzinfo=UTC)
    assert p.ends_at - p.starts_at == timedelta(minutes=90)
    assert tools.propose_event("x", "tomorrow 10am", 60, ["arif@example.com"], "", ctx())[
        "status"] == "error"


def test_propose_slides_tool(c):
    out = tools.propose_slides("Session 5", "", OUTLINE["slides"], [], ctx())
    assert out["status"] == "deck_created" and "share_action_id" not in out
    shared = tools.propose_slides("Session 5", "", OUTLINE["slides"], ["arif@example.com"], ctx())
    assert c.actions.get(shared["share_action_id"]).type == "share_deck"
    assert tools.propose_slides("x", "", [], [], ctx())["status"] == "error"


@pytest.fixture
def client():
    container = build_container(Settings(_env_file=None, mail_backend="fake",
                                         repo_backend="memory"))
    app.dependency_overrides[get_container] = lambda: container
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_event_and_slides_endpoints(client):
    r = client.post("/commands/propose-event", json={
        "title": "Session 5", "starts_at": "2026-12-27T10:00:00+05:30",
        "ends_at": "2026-12-27T11:00:00+05:30", "attendees": ["arif@example.com"]})
    assert r.status_code == 200, r.text
    action = r.json()
    assert action["payload"]["kind"] == "event"
    assert client.patch(f"/actions/{action['id']}", json={"subject": "x"}).status_code == 409
    approved = client.post(f"/actions/{action['id']}/approve", json={"version": 1}).json()
    assert approved["status"] == "sent" and approved["provider_refs"]["meet_link"]
    bad = client.post("/commands/propose-event", json={
        "title": "x", "starts_at": "2026-12-27T10:00:00+05:30",
        "ends_at": "2026-12-27T09:00:00+05:30", "attendees": ["arif@example.com"]})
    assert bad.status_code == 422
    r = client.post("/commands/build-slides", json={"outline": OUTLINE,
                                                    "share_with": ["arif@example.com"]})
    assert r.status_code == 200, r.text
    assert r.json()["deck"]["url"].startswith("https://") and r.json()["share_action_id"]
