"""Google OAuth (web flow) and per-user credentials.

Flow: /auth/google/start -> Google consent -> /auth/google/callback -> store refresh token.
Prod: encrypt the refresh token with Cloud KMS and store it in Firestore
(`connections/{owner_id}_google`). Dev: in-memory store below.
Set the OAuth consent screen to "In production" or refresh tokens expire after 7 days.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Protocol

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

from app.config import Settings

SCOPES_PHASE_1 = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.compose",
]
SCOPES_CALENDAR = ["https://www.googleapis.com/auth/calendar.events"]
# drive.file: only files this app created (decks and the template), not the whole Drive.
SCOPES_SLIDES = ["https://www.googleapis.com/auth/presentations",
                 "https://www.googleapis.com/auth/drive.file"]
SCOPES_REPLIES = ["https://www.googleapis.com/auth/gmail.readonly"]
SCOPES = SCOPES_PHASE_1 + SCOPES_CALENDAR + SCOPES_SLIDES  # what Connect Google asks for now

# If the user unticks an optional permission, Google returns fewer scopes than requested.
# Accept the token anyway; the feature that needs the missing scope fails with a clear error.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")


class NeedsReauth(Exception):
    pass


class TokenStore(Protocol):
    def save(self, owner_id: str, token_json: str) -> None: ...
    def load(self, owner_id: str) -> str | None: ...


class InMemoryTokenStore:
    def __init__(self) -> None:
        self._tokens: dict[str, str] = {}

    def save(self, owner_id: str, token_json: str) -> None:
        self._tokens[owner_id] = token_json

    def load(self, owner_id: str) -> str | None:
        return self._tokens.get(owner_id)


class GoogleAuth:
    def __init__(self, settings: Settings, store: TokenStore):
        self._s = settings
        self._store = store
        self._verifiers: dict[str, str] = {}  # state -> PKCE verifier (use Firestore in prod)

    def _flow(self, scopes: list[str], state: str | None = None) -> Flow:
        config = {
            "web": {
                "client_id": self._s.google_oauth_client_id,
                "client_secret": self._s.google_oauth_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [self._s.google_oauth_redirect_uri],
            }
        }
        flow = Flow.from_client_config(config, scopes=scopes, state=state)
        flow.redirect_uri = self._s.google_oauth_redirect_uri
        return flow

    def _sign(self, value: str) -> str:
        mac = hmac.new(self._s.session_secret.encode(), value.encode(), hashlib.sha256)
        return f"{value}.{mac.hexdigest()[:16]}"

    def _verify(self, state: str) -> str:
        value, _, _sig = state.rpartition(".")
        if not hmac.compare_digest(self._sign(value), state):
            raise PermissionError("bad OAuth state")
        return value.split(":", 1)[0]

    def start(self, owner_id: str, scopes: list[str] | None = None) -> str:
        state = self._sign(f"{owner_id}:{secrets.token_urlsafe(8)}")
        flow = self._flow(scopes or SCOPES, state=state)
        url, _ = flow.authorization_url(
            access_type="offline", prompt="consent", include_granted_scopes="true"
        )
        if flow.code_verifier:
            self._verifiers[state] = flow.code_verifier
        return url

    def callback(self, code: str, state: str) -> str:
        owner_id = self._verify(state)
        flow = self._flow(SCOPES, state=state)
        flow.code_verifier = self._verifiers.pop(state, None)
        flow.fetch_token(code=code)
        creds = flow.credentials
        if not creds.refresh_token:
            raise NeedsReauth("no refresh token returned; revoke app access and reconnect")
        self._store.save(owner_id, creds.to_json())
        return owner_id

    def credentials(self, owner_id: str) -> Credentials:
        import json

        raw = self._store.load(owner_id)
        if raw is None:
            raise NeedsReauth("Google not connected")
        creds = Credentials.from_authorized_user_info(json.loads(raw))
        if not creds.valid:
            try:
                creds.refresh(Request())
            except Exception as exc:  # invalid_grant etc.
                raise NeedsReauth(str(exc)) from exc
            self._store.save(owner_id, creds.to_json())
        return creds
