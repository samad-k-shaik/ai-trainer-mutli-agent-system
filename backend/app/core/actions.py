"""ActionService: the approval gate. The only code path that can send anything."""

from __future__ import annotations

import html as _html
from datetime import datetime, timedelta
from typing import Any

from app.core.models import (
    Action,
    ActionEvent,
    ActionStatus,
    ActionType,
    EmailPayload,
    EventPayload,
    ShareDeckPayload,
    utcnow,
)
from app.core.ports import (
    ActionRepo,
    CalendarProvider,
    EventBus,
    LinkChecker,
    MailProvider,
    SlidesProvider,
)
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


class NotEditable(ActionError):
    """Only email drafts can be edited; propose a new invite or share instead."""


class InvalidEvent(ActionError):
    pass


MAX_EVENT = timedelta(hours=8)


class ActionService:
    def __init__(
        self,
        repo: ActionRepo,
        mail: MailProvider,
        templates: TemplateService,
        students: StudentService,
        bus: EventBus,
        links: LinkChecker | None = None,
        calendar: CalendarProvider | None = None,
        slides: SlidesProvider | None = None,
    ):
        self._links = links
        self._calendar = calendar
        self._slides = slides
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
        recipients = self.check_recipients(owner_id, to, allowed_extra)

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

    def propose_event(
        self,
        owner_id: str,
        title: str,
        starts_at: datetime,
        ends_at: datetime,
        attendees: list[str],
        *,
        timezone: str,
        description: str = "",
        add_meet: bool = True,
        allowed_extra: set[str] | None = None,
        command_id: str | None = None,
    ) -> Action:
        """Park a calendar invite for approval. Nothing reaches Google Calendar yet."""
        recipients = self.check_recipients(owner_id, attendees, allowed_extra)
        title = " ".join(title.split())
        if not title:
            raise InvalidEvent("title is required")
        if starts_at.tzinfo is None or ends_at.tzinfo is None:
            raise InvalidEvent("start and end need a timezone")
        if not timedelta(0) < ends_at - starts_at <= MAX_EVENT:
            raise InvalidEvent("the event must end after it starts and last at most 8 hours")
        description = description.strip()[:4000]
        payload = EventPayload(
            to=recipients, subject=title[:200], starts_at=starts_at, ends_at=ends_at,
            timezone=timezone, description=description, add_meet=add_meet,
            html=_event_preview(title, starts_at, ends_at, timezone, recipients, description,
                                add_meet),
        )
        return self._park(owner_id, ActionType.CALENDAR_EVENT, payload, command_id)

    def propose_share_deck(
        self,
        owner_id: str,
        deck_id: str,
        deck_url: str,
        title: str,
        to: list[str],
        *,
        allowed_extra: set[str] | None = None,
        command_id: str | None = None,
    ) -> Action:
        """Park "give these students view access to this deck" for approval (rule 8)."""
        recipients = self.check_recipients(owner_id, to, allowed_extra)
        subject = f"Share slides: {' '.join(title.split())}"[:200]
        payload = ShareDeckPayload(
            to=recipients, subject=subject, deck_id=deck_id, deck_url=deck_url,
            html=(f"<p>Give view access to <a href=\"{_html.escape(deck_url)}\">"
                  f"{_html.escape(title)}</a> for:</p><ul>"
                  + "".join(f"<li>{_html.escape(r)}</li>" for r in recipients) + "</ul>"
                  "<p>Google sends each person a notification email.</p>"),
        )
        return self._park(owner_id, ActionType.SHARE_DECK, payload, command_id)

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
        if not isinstance(action.payload, EmailPayload):
            raise NotEditable(f"{action.payload.kind} actions can't be edited; reject and propose again")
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
            ref_updates = self._perform(claimed)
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
        refs = claimed.provider_refs.model_copy(update=ref_updates)
        done = self._repo.compare_and_set(
            action_id, ActionStatus.EXECUTING, None,
            {"status": ActionStatus.SENT, "provider_refs": refs, "error": None,
             "updated_at": utcnow()},
        )
        assert done is not None
        self._audit(done, ActionStatus.EXECUTING, ActionStatus.SENT, "executor")
        self._bus.publish("action.sent", {"action_id": action_id, "kind": done.payload.kind,
                                          "thread_id": refs.thread_id, "owner_id": done.owner_id})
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

    def _perform(self, action: Action) -> dict[str, Any]:
        """The one place that acts on the outside world, and only for an approved action."""
        payload = action.payload
        if isinstance(payload, EmailPayload):
            sent = self._mail.send_draft(action.owner_id, action.provider_refs.draft_id or "")
            return {"message_id": sent.message_id, "thread_id": sent.thread_id}
        if isinstance(payload, EventPayload):
            if self._calendar is None:
                raise RuntimeError("calendar is not configured")
            # A fixed id per action: a retry after a lost response can't create a duplicate.
            ref = self._calendar.create_event(action.owner_id, _event_id(action.id), payload)
            return {"event_id": ref.event_id, "event_link": ref.html_link or None,
                    "meet_link": ref.meet_link or None}
        if self._slides is None:
            raise RuntimeError("slides are not configured")
        self._slides.share(action.owner_id, payload.deck_id, payload.to)
        return {}

    def check_recipients(self, owner_id: str, to: list[str],
                          allowed_extra: set[str] | None) -> list[str]:
        """Known active students, or addresses that appeared in the user's command (rule 5)."""
        recipients = list(dict.fromkeys(a.strip().lower() for a in to if a.strip()))
        if not recipients:
            raise RecipientNotAllowed("no recipients")
        allowed = self._students.known_emails(owner_id) | {
            a.lower() for a in (allowed_extra or set())
        }
        unknown = [r for r in recipients if r not in allowed]
        if unknown:
            raise RecipientNotAllowed(f"not a known student or in your command: {unknown}")
        return recipients

    def _park(self, owner_id: str, kind: ActionType, payload: EventPayload | ShareDeckPayload,
              command_id: str | None) -> Action:
        action = Action(owner_id=owner_id, type=kind, payload=payload,
                        content_hash=payload.content_hash(), command_id=command_id)
        self._repo.create(action)
        self._audit(action, None, ActionStatus.PENDING_APPROVAL, actor="agent")
        self._bus.publish("action.proposed", {"action_id": action.id, "owner_id": owner_id})
        return action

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


def _event_id(action_id: str) -> str:
    """Calendar event ids allow only a-v and 0-9; action ids are act_<hex>."""
    return "ta" + action_id.removeprefix("act_").lower()


def _event_preview(title: str, starts_at: datetime, ends_at: datetime, timezone: str,
                   attendees: list[str], description: str, add_meet: bool) -> str:
    e = _html.escape
    when = f"{starts_at.isoformat(timespec='minutes')} to {ends_at.isoformat(timespec='minutes')}"
    rows = [f"<p><strong>{e(title)}</strong></p>",
            f"<p>{e(when)} ({e(timezone)})</p>",
            "<p>Google Meet link added when it is created.</p>" if add_meet else "",
            "<p>Invites:</p><ul>" + "".join(f"<li>{e(a)}</li>" for a in attendees) + "</ul>"]
    if description:
        rows.append("<p>" + e(description).replace("\n", "<br>") + "</p>")
    return "".join(rows)
