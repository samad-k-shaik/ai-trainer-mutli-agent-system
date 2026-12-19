from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.models import Session
from app.core.sessions import SessionError, SessionNotFound
from app.core.students import StudentError, StudentNotFound
from app.deps import Container, get_container

router = APIRouter(prefix="/sessions", tags=["sessions"])


class SessionCreate(BaseModel):
    batch_id: str
    starts_at: datetime
    title: str = ""
    topics_covered: list[str] = []
    notes: str = ""
    student_notes: dict[str, str] = {}


class SessionUpdate(BaseModel):
    title: str | None = None
    topics_covered: list[str] | None = None
    notes: str | None = None
    student_notes: dict[str, str] | None = None


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, SessionNotFound):
        return HTTPException(404, "session not found")
    if isinstance(exc, StudentNotFound):
        return HTTPException(422, f"unknown student in student_notes: {exc}")
    return HTTPException(422, str(exc))


@router.get("", response_model=list[Session])
def list_sessions(batch_id: str | None = None, limit: int = 50,
                  c: Container = Depends(get_container)):
    return c.sessions.list(c.settings.owner_id, batch_id, limit=min(max(limit, 1), 200))


@router.post("", response_model=Session, status_code=201)
def record_session(body: SessionCreate, c: Container = Depends(get_container)):
    try:
        return c.sessions.record(c.settings.owner_id, **body.model_dump())
    except (SessionError, StudentError) as exc:
        raise _http(exc) from exc


@router.patch("/{session_id}", response_model=Session)
def update_session(session_id: str, body: SessionUpdate, c: Container = Depends(get_container)):
    try:
        return c.sessions.update(c.settings.owner_id, session_id, **body.model_dump())
    except (SessionError, StudentError) as exc:
        raise _http(exc) from exc
