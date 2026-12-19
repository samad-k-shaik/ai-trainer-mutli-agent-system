"""GoogleCalendarProvider: implements core.ports.CalendarProvider with the Calendar API."""

from __future__ import annotations

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.core.models import EventPayload
from app.core.ports import EventRef
from app.providers.google_auth import GoogleAuth


def event_body(event_id: str, p: EventPayload) -> dict:
    body: dict = {
        "id": event_id,
        "summary": p.subject,
        "description": p.description,
        "start": {"dateTime": p.starts_at.isoformat(), "timeZone": p.timezone},
        "end": {"dateTime": p.ends_at.isoformat(), "timeZone": p.timezone},
        "attendees": [{"email": a} for a in p.to],
        "reminders": {"useDefault": True},
    }
    if p.add_meet:
        body["conferenceData"] = {"createRequest": {
            "requestId": event_id, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
    return body


def event_ref(event: dict) -> EventRef:
    meet = event.get("hangoutLink", "")
    for entry in event.get("conferenceData", {}).get("entryPoints", []):
        if entry.get("entryPointType") == "video":
            meet = entry.get("uri", meet)
    return EventRef(event_id=event["id"], html_link=event.get("htmlLink", ""), meet_link=meet)


class GoogleCalendarProvider:
    def __init__(self, auth: GoogleAuth):
        self._auth = auth

    def create_event(self, owner_id: str, event_id: str, payload: EventPayload) -> EventRef:
        events = build("calendar", "v3", credentials=self._auth.credentials(owner_id),
                       cache_discovery=False).events()
        try:
            created = events.insert(calendarId="primary", body=event_body(event_id, payload),
                                    conferenceDataVersion=1, sendUpdates="all").execute()
        except HttpError as exc:
            if exc.resp.status != 409:  # 409: this id exists, so a previous try succeeded
                raise
            created = events.get(calendarId="primary", eventId=event_id).execute()
        return event_ref(created)
