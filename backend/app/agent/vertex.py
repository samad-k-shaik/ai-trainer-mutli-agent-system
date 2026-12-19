"""Point the Google GenAI / ADK clients at Vertex AI in our project.

pydantic-settings reads `.env` into Settings but does not export it, while the Google
clients read os.environ. The quota project tells Google which project to bill when the
local Application Default Credentials (a user login) have none of their own.
"""

from __future__ import annotations

import os

from app.config import Settings


def configure_vertex(settings: Settings) -> None:
    if not settings.google_cloud_project:
        return  # nothing to point at; callers that need Gemini raise a clear error
    os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", settings.google_cloud_project)
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", settings.google_cloud_location)
    os.environ.setdefault("GOOGLE_CLOUD_QUOTA_PROJECT", settings.google_cloud_project)
