"""Commands: what the UI or a channel adapter sends in.

Phase 1 exposes a structured endpoint (no LLM) so the gate can be tested end to end.
Phase 2 adds POST /commands with natural language, routed to the ADK agent.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.actions import RecipientNotAllowed
from app.core.models import Action, Student
from app.core.templates import TemplateValidationError
from app.deps import Container, get_container

router = APIRouter(tags=["commands"])


class ProposeEmailBody(BaseModel):
    template_id: str
    to: list[str]
    variables: dict[str, Any] = {}


@router.post("/commands/propose-email", response_model=Action)
def propose_email(body: ProposeEmailBody, c: Container = Depends(get_container)):
    try:
        return c.actions.propose_email(
            c.settings.owner_id, body.template_id, body.to, body.variables,
            allowed_extra=set(body.to),  # explicit UI form = the user typed these
        )
    except (RecipientNotAllowed, TemplateValidationError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/students", response_model=list[Student])
def list_students(q: str = "", c: Container = Depends(get_container)):
    return c.students.find(c.settings.owner_id, q)


@router.get("/templates")
def list_templates(c: Container = Depends(get_container)):
    return [t.model_dump(exclude={"body"}) for t in c.templates.list()]
