"""GoogleSlidesProvider: implements core.ports.SlidesProvider with the Slides and Drive APIs.

The template is a deck this app creates once, named TEMPLATE_NAME, which the trainer styles
in Google Slides. Because the app created it, the narrow `drive.file` scope can find and
copy it. Each deck is a copy: the cover's {{title}} / {{subtitle}} are replaced, content
slides use the template's "Title and body" layout, and notes go into speaker notes.
"""

from __future__ import annotations

from googleapiclient.discovery import build

from app.core.models import DeckOutline
from app.core.ports import DeckRef
from app.providers.google_auth import GoogleAuth

TEMPLATE_NAME = "Training Assistant – slide template"
_MIME = "application/vnd.google-apps.presentation"


def deck_url(deck_id: str) -> str:
    return f"https://docs.google.com/presentation/d/{deck_id}/edit"


def slide_id(i: int) -> str:
    return f"ta_slide_{i:03d}"


def find_layout_id(presentation: dict) -> str | None:
    for layout in presentation.get("layouts", []):
        if layout.get("layoutProperties", {}).get("name") == "TITLE_AND_BODY":
            return layout["objectId"]
    return None


def content_requests(outline: DeckOutline, layout_id: str | None) -> list[dict]:
    reqs: list[dict] = [
        {"replaceAllText": {"containsText": {"text": "{{title}}", "matchCase": True},
                            "replaceText": outline.title}},
        {"replaceAllText": {"containsText": {"text": "{{subtitle}}", "matchCase": True},
                            "replaceText": outline.subtitle}},
    ]
    layout = {"layoutId": layout_id} if layout_id else {"predefinedLayout": "TITLE_AND_BODY"}
    for i, s in enumerate(outline.slides):
        sid = slide_id(i)
        reqs.append({"createSlide": {
            "objectId": sid,
            "insertionIndex": 1 + i,  # after the cover; template's closing slides stay last
            "slideLayoutReference": layout,
            "placeholderIdMappings": [
                {"layoutPlaceholder": {"type": "TITLE", "index": 0}, "objectId": f"{sid}_t"},
                {"layoutPlaceholder": {"type": "BODY", "index": 0}, "objectId": f"{sid}_b"},
            ],
        }})
        reqs.append({"insertText": {"objectId": f"{sid}_t", "text": s.title}})
        if s.bullets:
            reqs.append({"insertText": {"objectId": f"{sid}_b", "text": "\n".join(s.bullets)}})
    return reqs


def notes_requests(presentation: dict, outline: DeckOutline) -> list[dict]:
    notes_ids = {
        slide["objectId"]: slide.get("slideProperties", {}).get("notesPage", {})
        .get("notesProperties", {}).get("speakerNotesObjectId")
        for slide in presentation.get("slides", [])
    }
    reqs = []
    for i, s in enumerate(outline.slides):
        target = notes_ids.get(slide_id(i))
        if s.notes and target:
            reqs.append({"insertText": {"objectId": target, "text": s.notes}})
    return reqs


def cover_placeholder_requests(presentation: dict) -> list[dict]:
    """Put {{title}} / {{subtitle}} into a new template's cover slide."""
    slides = presentation.get("slides", [])
    if not slides:
        return []
    texts = {"CENTERED_TITLE": "{{title}}", "TITLE": "{{title}}", "SUBTITLE": "{{subtitle}}"}
    reqs = []
    for element in slides[0].get("pageElements", []):
        kind = element.get("shape", {}).get("placeholder", {}).get("type")
        if kind in texts:
            reqs.append({"insertText": {"objectId": element["objectId"], "text": texts[kind]}})
    return reqs


class GoogleSlidesProvider:
    def __init__(self, auth: GoogleAuth):
        self._auth = auth

    def _svc(self, owner_id: str, api: str, version: str):
        return build(api, version, credentials=self._auth.credentials(owner_id),
                     cache_discovery=False)

    def build_deck(self, owner_id: str, outline: DeckOutline) -> DeckRef:
        drive = self._svc(owner_id, "drive", "v3")
        slides = self._svc(owner_id, "slides", "v1").presentations()
        template_id = self._find_template(drive) or self._create_template(slides)
        deck_id = drive.files().copy(fileId=template_id, body={"name": outline.title},
                                     fields="id").execute()["id"]
        layout_id = find_layout_id(slides.get(presentationId=deck_id).execute())
        slides.batchUpdate(presentationId=deck_id,
                           body={"requests": content_requests(outline, layout_id)}).execute()
        notes = notes_requests(slides.get(presentationId=deck_id).execute(), outline)
        if notes:
            slides.batchUpdate(presentationId=deck_id, body={"requests": notes}).execute()
        return DeckRef(deck_id=deck_id, url=deck_url(deck_id))

    def share(self, owner_id: str, deck_id: str, emails: list[str]) -> None:
        permissions = self._svc(owner_id, "drive", "v3").permissions()
        for email in emails:
            permissions.create(fileId=deck_id, sendNotificationEmail=True, fields="id",
                               body={"type": "user", "role": "reader",
                                     "emailAddress": email}).execute()

    def _find_template(self, drive) -> str | None:
        found = drive.files().list(
            q=f"name = '{TEMPLATE_NAME}' and mimeType = '{_MIME}' and trashed = false",
            spaces="drive", fields="files(id)", pageSize=1).execute().get("files", [])
        return found[0]["id"] if found else None

    def _create_template(self, slides) -> str:
        template_id = slides.create(body={"title": TEMPLATE_NAME}).execute()["presentationId"]
        reqs = cover_placeholder_requests(slides.get(presentationId=template_id).execute())
        if reqs:
            slides.batchUpdate(presentationId=template_id, body={"requests": reqs}).execute()
        return template_id
