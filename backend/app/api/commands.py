"""Commands: what the UI or a channel adapter sends in.

POST /commands runs natural language through the coordinator agent, which can only propose.
POST /commands/propose-email is the structured form (no LLM), used by the Compose page.
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent.runner import CommandResult, CommandRunnerPort, UnknownConversation
from app.config import get_settings
from app.core.actions import InvalidEvent, RecipientNotAllowed
from app.core.models import Action, DeckOutline
from app.core.slides import BuiltDeck
from app.core.templates import TemplateValidationError
from app.deps import Container, get_container

router = APIRouter(tags=["commands"])


class CommandBody(BaseModel):
    text: str
    session_id: str | None = None  # continue a conversation (answer the agent's question)


@lru_cache
def get_command_runner() -> CommandRunnerPort:
    from app.agent.runner import CommandRunner

    return CommandRunner(get_settings())


@router.post("/commands", response_model=CommandResult)
async def run_command(body: CommandBody,
                      runner: CommandRunnerPort = Depends(get_command_runner)):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "text is required")
    if len(text) > 4000:
        raise HTTPException(422, "text is too long (max 4000 characters)")
    try:
        return await runner.run(text, body.session_id)
    except UnknownConversation as exc:
        raise HTTPException(404, "conversation not found; start a new one") from exc
    except Exception as exc:
        raise HTTPException(502, f"agent failed: {type(exc).__name__}: {str(exc)[:300]}") from exc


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


@router.get("/templates")
def list_templates(c: Container = Depends(get_container)):
    return [t.model_dump(exclude={"body"}) for t in c.templates.list()]


class ProposeEventBody(BaseModel):
    title: str
    starts_at: datetime
    ends_at: datetime
    attendees: list[str]
    description: str = ""
    add_meet: bool = True
    timezone: str | None = None  # defaults to TIMEZONE in settings


@router.post("/commands/propose-event", response_model=Action)
def propose_event(body: ProposeEventBody, c: Container = Depends(get_container)):
    try:
        return c.actions.propose_event(
            c.settings.owner_id, body.title, body.starts_at, body.ends_at, body.attendees,
            timezone=body.timezone or c.settings.timezone, description=body.description,
            add_meet=body.add_meet, allowed_extra=set(body.attendees),
        )
    except (RecipientNotAllowed, InvalidEvent) as exc:
        raise HTTPException(422, str(exc)) from exc


class BuildSlidesBody(BaseModel):
    outline: DeckOutline
    share_with: list[str] = []


@router.post("/commands/build-slides", response_model=BuiltDeck)
def build_slides(body: BuildSlidesBody, c: Container = Depends(get_container)):
    try:
        return c.slides.build(c.settings.owner_id, body.outline, share_with=body.share_with,
                              allowed_extra=set(body.share_with))
    except RecipientNotAllowed as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"slides failed: {type(exc).__name__}: {str(exc)[:300]}") from exc
