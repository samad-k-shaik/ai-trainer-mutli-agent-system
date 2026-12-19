"""VideoService: YouTube videos for a topic, in the language the trainer asks for.

Links are built in code from YouTube video ids, never taken from model text. Filters:
public, between 2 minutes and 3 hours (no Shorts, no marathon streams), language match,
then most watched first, at most 2 per channel.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from app.core.models import Resource
from app.core.ports import VideoCandidate, VideoSearcher

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
MIN_SECONDS, MAX_SECONDS = 120, 3 * 3600

LANGUAGES: dict[str, tuple[str, str]] = {  # code -> (name, script character range)
    "en": ("english", ""),
    "te": ("telugu", "ఀ-౿"),
    "hi": ("hindi", "ऀ-ॿ"),
    "ta": ("tamil", "஀-௿"),
    "kn": ("kannada", "ಀ-೿"),
    "ml": ("malayalam", "ഀ-ൿ"),
}


class VideoResult(BaseModel):
    resources: list[Resource]
    considered: int  # candidates YouTube returned before filtering


class VideoService:
    def __init__(self, searcher: VideoSearcher):
        self._searcher = searcher

    def find(self, topic: str, language: str = "en", max_videos: int = 3) -> VideoResult:
        topic = " ".join(topic.split())
        if not topic:
            raise ValueError("topic is required")
        lang = language.strip().lower()[:2] or "en"
        if lang not in LANGUAGES:
            raise ValueError(f"unsupported language {language!r}; use one of {sorted(LANGUAGES)}")
        name, _ = LANGUAGES[lang]
        query = topic if lang == "en" or name in topic.lower() else f"{topic} {name}"
        candidates = self._searcher.search(query, lang, max_results=15)

        kept = [c for c in candidates if _usable(c) and _speaks(c, lang)]
        kept.sort(key=lambda c: c.view_count, reverse=True)
        per_channel: dict[str, int] = {}
        resources: list[Resource] = []
        for c in kept:
            if len(resources) >= max_videos:
                break
            if per_channel.get(c.channel, 0) >= 2:
                continue
            per_channel[c.channel] = per_channel.get(c.channel, 0) + 1
            minutes = max(1, round(c.duration_seconds / 60))
            resources.append(Resource(
                title=c.title[:200],
                url=f"https://www.youtube.com/watch?v={c.video_id}",
                kind="video",
                language=lang,
                why=f"{c.channel}, {minutes} min",
            ))
        return VideoResult(resources=resources, considered=len(candidates))


def _usable(c: VideoCandidate) -> bool:
    return (c.public and bool(_VIDEO_ID.match(c.video_id))
            and MIN_SECONDS <= c.duration_seconds <= MAX_SECONDS)


def _speaks(c: VideoCandidate, lang: str) -> bool:
    """Audio language when YouTube knows it; otherwise the language name or script in text."""
    if c.audio_language:
        return c.audio_language.lower().startswith(lang)
    if lang == "en":
        return True  # untagged videos are mostly English; others need evidence
    name, script = LANGUAGES[lang]
    text = f"{c.title} {c.description}"
    return name in text.lower() or bool(script and re.search(f"[{script}]", text))
