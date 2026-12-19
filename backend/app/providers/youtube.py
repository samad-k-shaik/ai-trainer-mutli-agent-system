"""YouTubeVideoSearcher: implements core.ports.VideoSearcher with the YouTube Data API v3.

Uses an API key (no OAuth). The key travels as a query parameter, so error messages are
built here without the request URL, and the key is never logged.
"""

from __future__ import annotations

import re

import httpx

from app.core.ports import VideoCandidate

_API = "https://www.googleapis.com/youtube/v3"
_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


class YouTubeError(RuntimeError):
    pass


def parse_duration(value: str) -> int:
    """ISO 8601 duration such as PT18M51S or P1DT2H to seconds; 0 if unknown (e.g. live)."""
    match = _DURATION.match(value or "")
    if not match:
        return 0
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


class YouTubeVideoSearcher:
    def __init__(self, api_key: str, *, transport: httpx.BaseTransport | None = None,
                 timeout: float = 10.0) -> None:
        self._key = api_key
        self._client = httpx.Client(base_url=_API, transport=transport, timeout=timeout)

    def search(self, query: str, language: str | None, max_results: int) -> list[VideoCandidate]:
        if not self._key:
            raise YouTubeError("YOUTUBE_API_KEY is not set in backend/.env")
        params = {"part": "snippet", "type": "video", "q": query, "safeSearch": "strict",
                  "maxResults": max(1, min(max_results, 25))}
        if language:
            params["relevanceLanguage"] = language
        found = self._get("/search", params)
        ids = [i["id"]["videoId"] for i in found.get("items", []) if i.get("id", {}).get("videoId")]
        if not ids:
            return []
        details = self._get("/videos", {"part": "snippet,contentDetails,statistics,status",
                                        "id": ",".join(ids)})
        return [_candidate(item) for item in details.get("items", [])]

    def _get(self, path: str, params: dict) -> dict:
        try:
            resp = self._client.get(path, params={**params, "key": self._key})
        except httpx.HTTPError as exc:
            raise YouTubeError(f"YouTube request failed: {type(exc).__name__}") from None
        if resp.status_code != 200:
            try:
                message = resp.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = resp.reason_phrase
            raise YouTubeError(f"YouTube API error {resp.status_code}: {message[:200]}")
        return resp.json()


def _candidate(item: dict) -> VideoCandidate:
    snippet = item.get("snippet", {})
    return VideoCandidate(
        video_id=item.get("id", ""),
        title=snippet.get("title", ""),
        channel=snippet.get("channelTitle", ""),
        description=(snippet.get("description") or "")[:500],
        duration_seconds=parse_duration(item.get("contentDetails", {}).get("duration", "")),
        audio_language=snippet.get("defaultAudioLanguage"),
        view_count=int(item.get("statistics", {}).get("viewCount", 0) or 0),
        public=item.get("status", {}).get("privacyStatus") == "public",
    )
