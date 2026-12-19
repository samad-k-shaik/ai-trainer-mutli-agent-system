from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.actions import AlreadyHandled, NotEditable, NotFound, StaleApproval
from app.core.models import Action, ActionStatus
from app.deps import Container, get_container

router = APIRouter(prefix="/actions", tags=["actions"])


class ApproveBody(BaseModel):
    version: int


class EditBody(BaseModel):
    subject: str | None = None
    html: str | None = None
    to: list[str] | None = None


def _errors(exc: Exception) -> HTTPException:
    if isinstance(exc, NotFound):
        return HTTPException(404, "action not found")
    if isinstance(exc, (AlreadyHandled, StaleApproval, NotEditable)):
        return HTTPException(409, f"{type(exc).__name__}: {exc}")
    raise exc


@router.get("", response_model=list[Action])
def list_actions(status: ActionStatus | None = None, c: Container = Depends(get_container)):
    return c.actions.list(c.settings.owner_id, status)


@router.get("/{action_id}", response_model=Action)
def get_action(action_id: str, c: Container = Depends(get_container)):
    try:
        return c.actions.get(action_id)
    except NotFound as exc:
        raise _errors(exc) from exc


@router.patch("/{action_id}", response_model=Action)
def edit_action(action_id: str, body: EditBody, c: Container = Depends(get_container)):
    try:
        return c.actions.edit(action_id, **body.model_dump(), actor=c.settings.owner_id)
    except (NotFound, AlreadyHandled, StaleApproval, NotEditable) as exc:
        raise _errors(exc) from exc


@router.post("/{action_id}/approve", response_model=Action)
def approve_action(action_id: str, body: ApproveBody, c: Container = Depends(get_container)):
    try:
        c.actions.approve(action_id, body.version, actor=c.settings.owner_id)
        # Dev: execute inline. Prod: enqueue a Cloud Task named exec-{action_id}.
        return c.actions.execute(action_id)
    except (NotFound, AlreadyHandled, StaleApproval) as exc:
        raise _errors(exc) from exc


@router.post("/{action_id}/reject", response_model=Action)
def reject_action(action_id: str, c: Container = Depends(get_container)):
    try:
        return c.actions.reject(action_id, actor=c.settings.owner_id)
    except (NotFound, AlreadyHandled) as exc:
        raise _errors(exc) from exc
