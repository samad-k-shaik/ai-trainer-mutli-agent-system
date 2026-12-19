from datetime import timedelta

import pytest

from app.config import Settings
from app.core.actions import (
    ActionService,
    AlreadyHandled,
    RecipientNotAllowed,
    StaleApproval,
)
from app.core.models import ActionStatus
from app.core.students import StudentService
from app.core.templates import TemplateService, TemplateValidationError
from app.deps import seed_students
from app.infra.memory import InMemoryActionRepo, InMemoryEventBus, InMemoryStudentRepo
from app.providers.fakes import FakeMailProvider

OWNER = "samad"
RECAP = {
    "student_name": "Arif",
    "session_no": 4,
    "topics": ["RAG basics", "Chunking"],
    "next_steps": ["Build the ingestion script"],
}


def make(fail_sends: int = 0):
    repo = InMemoryActionRepo()
    mail = FakeMailProvider(fail_sends=fail_sends)
    bus = InMemoryEventBus()
    svc = ActionService(
        repo,
        mail,
        TemplateService(Settings().templates_dir),
        StudentService(InMemoryStudentRepo(seed_students(OWNER))),
        bus,
    )
    return svc, repo, mail, bus


def propose(svc):
    return svc.propose_email(OWNER, "session_recap", ["arif@example.com"], RECAP)


def test_propose_creates_draft_and_waits():
    svc, repo, mail, bus = make()
    a = propose(svc)
    assert a.status == ActionStatus.PENDING_APPROVAL
    assert a.provider_refs.draft_id in mail.drafts
    assert mail.sent == []
    assert a.payload.subject == "Recap: session 4"
    assert ("action.proposed", {"action_id": a.id, "owner_id": OWNER}) in bus.published


def test_unknown_recipient_is_rejected():
    svc, *_ = make()
    with pytest.raises(RecipientNotAllowed):
        svc.propose_email(OWNER, "session_recap", ["stranger@evil.com"], RECAP)


def test_recipient_from_command_is_allowed():
    svc, *_ = make()
    a = svc.propose_email(OWNER, "session_recap", ["new@x.com"], RECAP,
                          allowed_extra={"new@x.com"})
    assert a.payload.to == ["new@x.com"]


def test_missing_template_variable():
    svc, *_ = make()
    with pytest.raises(TemplateValidationError):
        svc.propose_email(OWNER, "session_recap", ["arif@example.com"], {"student_name": "A"})


def test_list_variable_must_be_a_list():
    svc, repo, *_ = make()
    with pytest.raises(TemplateValidationError, match="must be lists"):
        svc.propose_email(OWNER, "session_recap", ["arif@example.com"],
                          {**RECAP, "topics": "RAG basics"})
    assert repo.list(OWNER) == []


def test_approve_then_execute_sends_exactly_once():
    svc, repo, mail, bus = make()
    a = propose(svc)
    svc.approve(a.id, a.version, actor=OWNER)
    sent = svc.execute(a.id)
    again = svc.execute(a.id)  # retried task must not double-send
    assert sent.status == again.status == ActionStatus.SENT
    assert len(mail.sent) == 1
    assert sent.provider_refs.thread_id


def test_double_approve_is_rejected():
    svc, *_ = make()
    a = propose(svc)
    svc.approve(a.id, a.version, actor=OWNER)
    with pytest.raises(AlreadyHandled):
        svc.approve(a.id, a.version, actor=OWNER)


def test_stale_version_cannot_be_approved():
    svc, *_ = make()
    a = propose(svc)
    edited = svc.edit(a.id, subject="Recap: session 4 (updated)", actor=OWNER)
    assert edited.version == 2
    with pytest.raises(StaleApproval):
        svc.approve(a.id, 1, actor=OWNER)
    svc.approve(a.id, 2, actor=OWNER)


def test_edit_updates_the_gmail_draft():
    svc, repo, mail, _ = make()
    a = propose(svc)
    svc.edit(a.id, subject="New subject", actor=OWNER)
    assert mail.drafts[a.provider_refs.draft_id]["subject"] == "New subject"


def test_reject_deletes_draft_and_blocks_send():
    svc, repo, mail, _ = make()
    a = propose(svc)
    svc.reject(a.id, actor=OWNER)
    assert a.provider_refs.draft_id in mail.deleted
    with pytest.raises(AlreadyHandled):
        svc.approve(a.id, a.version, actor=OWNER)


def test_execute_without_approval_is_impossible():
    svc, _, mail, _ = make()
    a = propose(svc)
    with pytest.raises(AlreadyHandled):
        svc.execute(a.id)
    assert mail.sent == []


def test_failed_send_is_retryable():
    svc, _, mail, _ = make(fail_sends=1)
    a = propose(svc)
    svc.approve(a.id, a.version, actor=OWNER)
    failed = svc.execute(a.id)
    assert failed.status == ActionStatus.FAILED
    ok = svc.execute(a.id)
    assert ok.status == ActionStatus.SENT and len(mail.sent) == 1


def test_stale_pending_actions_expire():
    svc, *_ = make()
    a = propose(svc)
    expired = svc.expire_stale(OWNER, max_age=timedelta(hours=48),
                               now=a.created_at + timedelta(hours=49))
    assert [e.id for e in expired] == [a.id]
    assert expired[0].status == ActionStatus.EXPIRED


def test_every_transition_is_audited():
    svc, repo, *_ = make()
    a = propose(svc)
    svc.approve(a.id, a.version, actor=OWNER)
    svc.execute(a.id)
    path = [e.to_status for e in repo.events if e.action_id == a.id]
    assert path == [ActionStatus.PENDING_APPROVAL, ActionStatus.APPROVED,
                    ActionStatus.EXECUTING, ActionStatus.SENT]
