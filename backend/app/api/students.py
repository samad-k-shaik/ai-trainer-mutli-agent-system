from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.models import Student
from app.core.students import DuplicateEmail, StudentError, StudentNotFound
from app.deps import Container, get_container

router = APIRouter(prefix="/students", tags=["students"])


class StudentCreate(BaseModel):
    name: str
    email: str
    batch_id: str | None = None


class StudentUpdate(BaseModel):
    name: str | None = None
    email: str | None = None
    batch_id: str | None = None  # "" clears the batch
    active: bool | None = None


def _http(exc: StudentError) -> HTTPException:
    if isinstance(exc, StudentNotFound):
        return HTTPException(404, "student not found")
    if isinstance(exc, DuplicateEmail):
        return HTTPException(409, str(exc))
    return HTTPException(422, str(exc))


@router.get("", response_model=list[Student])
def list_students(q: str = "", include_inactive: bool = False,
                  c: Container = Depends(get_container)):
    return c.students.find(c.settings.owner_id, q, include_inactive=include_inactive)


@router.post("", response_model=Student, status_code=201)
def add_student(body: StudentCreate, c: Container = Depends(get_container)):
    try:
        return c.students.add(c.settings.owner_id, body.name, body.email, body.batch_id)
    except StudentError as exc:
        raise _http(exc) from exc


@router.patch("/{student_id}", response_model=Student)
def update_student(student_id: str, body: StudentUpdate, c: Container = Depends(get_container)):
    try:
        return c.students.update(c.settings.owner_id, student_id, **body.model_dump())
    except StudentError as exc:
        raise _http(exc) from exc
