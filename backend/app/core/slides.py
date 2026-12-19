"""SlidesService: turn a model-written outline into a private deck built from the template.

Building the deck is like creating a Gmail draft: it stays private in the trainer's Drive.
Sharing it with students is a separate action that needs approval (CLAUDE.md rule 8).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.core.actions import ActionService
from app.core.models import DeckOutline
from app.core.ports import DeckRef, SlidesProvider


class BuiltDeck(BaseModel):
    deck: DeckRef
    share_action_id: str | None = None


class SlidesService:
    def __init__(self, provider: SlidesProvider, actions: ActionService):
        self._provider = provider
        self._actions = actions

    def build(
        self,
        owner_id: str,
        outline: DeckOutline | dict[str, Any],
        *,
        share_with: list[str] | None = None,
        allowed_extra: set[str] | None = None,
        command_id: str | None = None,
    ) -> BuiltDeck:
        clean = _clean(DeckOutline.model_validate(outline))
        # Recipients are checked before anything is created in Drive.
        if share_with:
            self._actions.check_recipients(owner_id, share_with, allowed_extra)
        deck = self._provider.build_deck(owner_id, clean)
        action_id = None
        if share_with:
            action = self._actions.propose_share_deck(
                owner_id, deck.deck_id, deck.url, clean.title, share_with,
                allowed_extra=allowed_extra, command_id=command_id)
            action_id = action.id
        return BuiltDeck(deck=deck, share_action_id=action_id)


def _clean(outline: DeckOutline) -> DeckOutline:
    def one_line(text: str) -> str:
        return " ".join(text.split())

    slides = [
        s.model_copy(update={
            "title": one_line(s.title),
            "bullets": [one_line(b) for b in s.bullets if one_line(b)],
            "notes": s.notes.strip(),
        })
        for s in outline.slides
    ]
    return outline.model_copy(update={"title": one_line(outline.title),
                                      "subtitle": one_line(outline.subtitle), "slides": slides})
