"""Domain models. No framework or Google imports here."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Discriminator, Field, Tag


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class ActionType(StrEnum):
    EMAIL = "email"
    CALENDAR_EVENT = "calendar_event"
    SHARE_DECK = "share_deck"


class ActionStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    SENT = "sent"
    FAILED = "failed"
    REJECTED = "rejected"
    EXPIRED = "expired"


class Student(BaseModel):
    id: str = Field(default_factory=lambda: new_id("stu"))
    owner_id: str
    name: str
    email: str
    batch_id: str | None = None
    active: bool = True


class Session(BaseModel):
    """One class: what was covered, so the agent remembers what a batch has learned."""

    id: str = Field(default_factory=lambda: new_id("ses"))
    owner_id: str
    batch_id: str
    starts_at: datetime
    title: str = ""
    topics_covered: list[str] = Field(default_factory=list)
    notes: str = ""
    student_notes: dict[str, str] = Field(default_factory=dict)  # student_id -> note
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Resource(BaseModel):
    """A link for students. Only links that passed the link check are used."""

    title: str
    url: str
    kind: str = "doc"  # doc | video
    language: str | None = None
    why: str = ""


class EmailPayload(BaseModel):
    kind: Literal["email"] = "email"
    to: list[str]
    subject: str
    html: str
    template_id: str
    variables: dict[str, Any] = Field(default_factory=dict)
    thread_id: str | None = None

    def content_hash(self) -> str:
        raw = "|".join([",".join(sorted(self.to)), self.subject, self.html])
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


class EventPayload(BaseModel):
    """A calendar invite. Created in Google Calendar only when approved."""

    kind: Literal["event"] = "event"
    to: list[str]  # attendees
    subject: str  # event title
    html: str  # preview for the approval card, rendered in code
    template_id: str = "calendar_invite"
    starts_at: datetime
    ends_at: datetime
    timezone: str
    description: str = ""
    add_meet: bool = True

    def content_hash(self) -> str:
        raw = "|".join([",".join(sorted(self.to)), self.subject, self.starts_at.isoformat(),
                        self.ends_at.isoformat(), self.timezone, self.description,
                        str(self.add_meet)])
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


class ShareDeckPayload(BaseModel):
    """Give students view access to a deck that already exists, privately, in my Drive."""

    kind: Literal["share_deck"] = "share_deck"
    to: list[str]
    subject: str
    html: str
    template_id: str = "share_deck"
    deck_id: str
    deck_url: str

    def content_hash(self) -> str:
        raw = "|".join([",".join(sorted(self.to)), self.deck_id])
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _payload_kind(value: Any) -> str:
    # Older actions were stored before `kind` existed: they are all emails.
    if isinstance(value, dict):
        return value.get("kind", "email")
    return getattr(value, "kind", "email")


Payload = Annotated[
    Annotated[EmailPayload, Tag("email")]
    | Annotated[EventPayload, Tag("event")]
    | Annotated[ShareDeckPayload, Tag("share_deck")],
    Discriminator(_payload_kind),
]


class SlideOutline(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    bullets: list[str] = Field(default_factory=list, max_length=8)
    notes: str = Field(default="", max_length=3000)  # speaker notes


class DeckOutline(BaseModel):
    """What the model writes. Code builds the deck from the trainer's template (rule 4)."""

    title: str = Field(min_length=1, max_length=120)
    subtitle: str = Field(default="", max_length=200)
    slides: list[SlideOutline] = Field(min_length=1, max_length=30)


class ProviderRefs(BaseModel):
    draft_id: str | None = None
    message_id: str | None = None
    thread_id: str | None = None
    event_id: str | None = None
    event_link: str | None = None
    meet_link: str | None = None


class Action(BaseModel):
    id: str = Field(default_factory=lambda: new_id("act"))
    owner_id: str
    type: ActionType
    status: ActionStatus = ActionStatus.PENDING_APPROVAL
    version: int = 1
    payload: Payload
    content_hash: str = ""
    provider_refs: ProviderRefs = Field(default_factory=ProviderRefs)
    command_id: str | None = None
    approved_by: str | None = None
    error: str | None = None
    attempts: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ActionEvent(BaseModel):
    """Audit row for every status transition."""

    action_id: str
    owner_id: str
    from_status: ActionStatus | None
    to_status: ActionStatus
    actor: str
    at: datetime = Field(default_factory=utcnow)
    note: str | None = None
