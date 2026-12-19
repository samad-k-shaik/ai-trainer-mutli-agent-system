from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from app.deps import Container, get_container

router = APIRouter(prefix="/auth/google", tags=["auth"])


@router.get("/start")
def start(c: Container = Depends(get_container)):
    return RedirectResponse(c.auth.start(c.settings.owner_id))


@router.get("/callback")
def callback(code: str, state: str, c: Container = Depends(get_container)):
    owner_id = c.auth.callback(code, state)
    return {"connected": True, "owner_id": owner_id}
