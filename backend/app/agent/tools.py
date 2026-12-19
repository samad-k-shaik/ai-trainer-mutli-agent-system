"""Agent tools: thin wrappers over core services. No send tool exists, by design."""

from __future__ import annotations

from typing import Any

from app.core.actions import RecipientNotAllowed
from app.core.templates import TemplateValidationError
from app.deps import get_container


def find_students(query: str = "") -> list[dict]:
    """Find active students by name or email. Empty query returns everyone."""
    c = get_container()
    return [s.model_dump(include={"name", "email", "batch_id"})
            for s in c.students.find(c.settings.owner_id, query)]


def list_templates(kind: str = "") -> list[dict]:
    """List email templates with their required variables. kind: invite, recap, followup.

    Variables named in `lists` must be passed as lists of strings.
    """
    c = get_container()
    return [t.model_dump(include={"id", "kind", "required", "lists"})
            for t in c.templates.list(kind or None)]


def propose_email(template_id: str, to: list[str], variables: dict[str, Any]) -> dict:
    """Create a Gmail draft from a template and queue it for Samad's approval.

    This does NOT send. Only known students' emails are accepted.
    Returns the action id and a preview for the reply to the user.
    """
    c = get_container()
    try:
        action = c.actions.propose_email(c.settings.owner_id, template_id, to, variables)
    except (RecipientNotAllowed, TemplateValidationError) as exc:
        return {"status": "error", "error": str(exc)}
    return {
        "status": "pending_approval",
        "action_id": action.id,
        "to": action.payload.to,
        "subject": action.payload.subject,
    }
