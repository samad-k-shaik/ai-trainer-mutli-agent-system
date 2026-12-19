"""ActionService: the approval gate. The only code path that can send anything."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.core.models import (
    Action,
    ActionEvent,
    ActionStatus,
    ActionType,
    EmailPayload,
    utcnow,
)
from app.core.ports import ActionRepo, EventBus, LinkChecker, MailProvider
from app.core.students import StudentService
from app.core.templates import TemplateService, TemplateValidationError

MAX_ATTEMPTS = 3


class ActionError(Exception):
    pass


class NotFound(ActionError):
    pass


class AlreadyHandled(ActionError):
    """The action is no longer in the status this operation needs."""


class StaleApproval(ActionError):
    """The draft changed after the approver saw it."""


class RecipientNotAllowed(ActionError):
    pass


class ActionService:
    def __init__(
        self,
        repo: ActionRepo,
        mail: MailProvider,
        templates: TemplateService,
        students: StudentService,
        bus: EventBus,
        links: LinkChecker | None = None,
    ):
        self._links = links
        self._repo = repo
        self._mail = mail
        self._templates = templates
        self._students = students
        self._bus = bus

    # ---- propose (agent-facing) ---------------------------------------------------------

    def propose_email(
        self,
        owner_id: str,
        template_id: str,
        to: list[str],
        variables: dict[str, Any],
        *,
        allowed_extra: set[str] | None = None,
        thread_id: str | None = None,
        command_id: str | None = None,
    ) -> Action:
        """Render a template, create a Gmail draft and park it for approval.

        `allowed_extra` = addresses that appeared verbatim in the user's command.
        """
        recipients = [addr.strip().lower() for addr in to if addr.strip()]
        if not recipients:
            raise RecipientNotAllowed("no recipients")
        allowed = self._students.known_emails(owner_id) | {
            a.lower() for a in (allowed_extra or set())
        }
        unknown = [r for r in recipients if r not in allowed]
        if unknown:
            raise RecipientNotAllowed(f"not a known student or in your command: {unknown}")

        variables = self._checked_links(template_id, variables)
        rendered = self._templates.render(template_id, variables)
        payload = EmailPayload(
            to=recipients,
            subject=rendered.subject,
            html=rendered.html,
            template_id=template_id,
            variables=variables,
            thread_id=thread_id,
        )
        draft = self._mail.create_draft(
            owner_id, payload.to, payload.subject, payload.html, thread_id
        )
        action = Action(
            owner_id=owner_id,
            type=ActionType.EMAIL,
            payload=payload,
            content_hash=payload.content_hash(),
            command_id=command_id,
        )
        action.provider_refs.draft_id = draft.draft_id
        self._repo.create(action)
        self._audit(action, None, ActionStatus.PENDING_APPROVAL, actor="agent")
        self._bus.publish("action.proposed", {"action_id": action.id, "owner_id": owner_id})
        return action

    # ---- human-facing -------------------------------------------------------------------

    def edit(
        self,
        action_id: str,
        *,
        subject: str | None = None,
        html: str | None = None,
        to: list[str] | None = None,
        actor: str,
    ) -> Action:
        action = self._require(action_id)
        if action.status != ActionStatus.PENDING_APPROVAL:
            raise AlreadyHandled(action.status)
        payload = action.payload.model_copy(
            update={
                k: v
                for k, v in {"subject": subject, "html": html, "to": to}.items()
                if v is not None
            }
        )
        self._mail.update_draft(
            action.owner_id, action.provider_refs.draft_id or "", payload.to, payload.subject,
            payload.html,
        )
        updated = self._repo.compare_and_set(
            action_id,
            ActionStatus.PENDING_APPROVAL,
            action.version,
            {
                "payload": payload,
                "content_hash": payload.content_hash(),
                "version": action.version + 1,
                "updated_at": utcnow(),
            },
        )
        if updated is None:
            raise StaleApproval("action changed while editing; reload and retry")
        self._audit(updated, ActionStatus.PENDING_APPROVAL, ActionStatus.PENDING_APPROVAL, actor,
                    note="edited")
        return updated

    def approve(self, action_id: str, version: int, actor: str) -> Action:
        action = self._require(action_id)
        if action.status != ActionStatus.PENDING_APPROVAL:
            raise AlreadyHandled(action.status)
        if action.version != version:
            raise StaleApproval(f"you approved v{version}, current is v{action.version}")
        updated = self._repo.compare_and_set(
            action_id,
            ActionStatus.PENDING_APPROVAL,
            version,
            {"status": ActionStatus.APPROVED, "approved_by": actor, "updated_at": utcnow()},
        )
        if updated is None:  # lost a race with another approver or an edit
            current = self._require(action_id)
            if current.status != ActionStatus.PENDING_APPROVAL:
                raise AlreadyHandled(current.status)
            raise StaleApproval(f"current is v{current.version}")
        self._audit(updated, ActionStatus.PENDING_APPROVAL, ActionStatus.APPROVED, actor)
        self._bus.publish("action.approved", {"action_id": action_id, "owner_id": updated.owner_id})
        return updated

    def reject(self, action_id: str, actor: str, *, reason: str = "rejected") -> Action:
        return self._close(action_id, ActionStatus.REJECTED, actor, reason)

    # ---- executor (Cloud Tasks / worker) --------------------------------------------------

    def execute(self, action_id: str) -> Action:
        """Send an approved action. Safe to call more than once."""
        action = self._require(action_id)
        if action.status == ActionStatus.SENT:
            return action
        if action.status == ActionStatus.FAILED and action.attempts >= MAX_ATTEMPTS:
            raise AlreadyHandled("failed: retry limit reached")
        claimed = self._repo.compare_and_set(
            action_id,
            action.status if action.status == ActionStatus.FAILED else ActionStatus.APPROVED,
            None,
            {"status": ActionStatus.EXECUTING, "attempts": action.attempts + 1,
             "updated_at": utcnow()},
        )
        if claimed is None:
            raise AlreadyHandled(action.status)
        self._audit(claimed, action.status, ActionStatus.EXECUTING, actor="executor")
        try:
            sent = self._mail.send_draft(claimed.owner_id, claimed.provider_refs.draft_id or "")
        except Exception as exc:  # noqa: BLE001 - provider errors vary
            failed = self._repo.compare_and_set(
                action_id, ActionStatus.EXECUTING, None,
                {"status": ActionStatus.FAILED, "error": str(exc), "updated_at": utcnow()},
            )
            assert failed is not None
            self._audit(failed, ActionStatus.EXECUTING, ActionStatus.FAILED, "executor",
                        note=str(exc))
            self._bus.publish("action.failed", {"action_id": action_id,
                                                "retryable": failed.attempts < MAX_ATTEMPTS})
            return failed
        refs = claimed.provider_refs.model_copy(
            update={"message_id": sent.message_id, "thread_id": sent.thread_id}
        )
        done = self._repo.compare_and_set(
            action_id, ActionStatus.EXECUTING, None,
            {"status": ActionStatus.SENT, "provider_refs": refs, "error": None,
             "updated_at": utcnow()},
        )
        assert done is not None
        self._audit(done, ActionStatus.EXECUTING, ActionStatus.SENT, "executor")
        self._bus.publish("action.sent", {"action_id": action_id, "thread_id": sent.thread_id,
                                          "owner_id": done.owner_id})
        return done

    def expire_stale(self, owner_id: str, max_age: timedelta = timedelta(hours=48),
                     now: datetime | None = None) -> list[Action]:
        cutoff = (now or utcnow()) - max_age
        expired = []
        for a in self._repo.list(owner_id, ActionStatus.PENDING_APPROVAL):
            if a.created_at < cutoff:
                expired.append(self._close(a.id, ActionStatus.EXPIRED, "scheduler", "expired"))
        return expired

    def list(self, owner_id: str, status: ActionStatus | None = None) -> list[Action]:
        return self._repo.list(owner_id, status)

    def get(self, action_id: str) -> Action:
        return self._require(action_id)

    # ---- helpers ----------------------------------------------------------------------------

    def _close(self, action_id: str, to: ActionStatus, actor: str, reason: str) -> Action:
        action = self._require(action_id)
        updated = self._repo.compare_and_set(
            action_id, ActionStatus.PENDING_APPROVAL, None,
            {"status": to, "error": reason, "updated_at": utcnow()},
        )
        if updated is None:
            raise AlreadyHandled(action.status)
        if updated.provider_refs.draft_id:
            self._mail.delete_draft(updated.owner_id, updated.provider_refs.draft_id)
        self._audit(updated, ActionStatus.PENDING_APPROVAL, to, actor, note=reason)
        return updated

    def _checked_links(self, template_id: str, variables: dict[str, Any]) -> dict[str, Any]:
        """Re-check every link the template carries; use the final URL (CLAUDE.md rule 12)."""
        template = self._templates.get(template_id)
        if not any(variables.get(key) for key in template.links):
            return variables  # no links in this draft (e.g. a recap without resources)
        self._templates.render(template_id, variables)  # shape errors first, with clear messages
        if self._links is None:
            raise TemplateValidationError(f"{template_id}: link checking is not configured")
        out = dict(variables)
        for key in template.links:
            items, failed = [], []
            for item in variables.get(key, []):
                checked = self._links.check(item["url"])
                if checked is None:
                    failed.append(item["url"])
                else:
                    items.append({**item, "url": checked.url})
            if failed:
                raise TemplateValidationError(
                    f"{template_id}: these links failed the check (not https, not public, or "
                    f"did not load): {failed}")
            out[key] = items
        return out

    def _require(self, action_id: str) -> Action:
        action = self._repo.get(action_id)
        if action is None:
            raise NotFound(action_id)
        return action

    def _audit(self, action: Action, frm: ActionStatus | None, to: ActionStatus, actor: str,
               note: str | None = None) -> None:
        self._repo.add_event(
            ActionEvent(action_id=action.id, owner_id=action.owner_id, from_status=frm,
                        to_status=to, actor=actor, note=note)
        )
