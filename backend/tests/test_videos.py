import json

import httpx
import pytest

from app.agent import tools
from app.config import Settings
from app.core.ports import CheckedLink, VideoCandidate
from app.core.videos import VideoService
from app.deps import build_container
from app.providers.youtube import YouTubeError, YouTubeVideoSearcher, parse_duration

OWNER = "samad"
SECRET_KEY = "AIzaTESTKEY-not-real-0000000000000000"


def vid(i: int, **kw) -> VideoCandidate:
    base = {"video_id": f"vid{i:08d}"[:11].ljust(11, "x"), "title": f"Video {i}",
            "channel": f"ch{i}", "duration_seconds": 600, "audio_language": "te",
            "view_count": 1000 * i}
    return VideoCandidate(**{**base, **kw})


class FakeSearcher:
    def __init__(self, items: list[VideoCandidate]) -> None:
        self.items, self.calls = items, []

    def search(self, query, language, max_results):
        self.calls.append((query, language, max_results))
        return self.items


# ---- duration -----------------------------------------------------------------------------


@pytest.mark.parametrize("value,seconds", [("PT18M51S", 1131), ("PT7M45S", 465), ("PT1H", 3600),
                                           ("P1DT2H", 93600), ("PT45S", 45), ("P0D", 0),
                                           ("", 0), ("nonsense", 0)])
def test_parse_duration(value, seconds):
    assert parse_duration(value) == seconds


# ---- service filters ----------------------------------------------------------------------


def test_filters_rank_and_build_links_in_code():
    items = [
        vid(1, title="RAG in Telugu", view_count=50_000),
        vid(2, duration_seconds=45),                       # Short
        vid(3, duration_seconds=5 * 3600),                 # too long
        vid(4, public=False),
        vid(5, audio_language="hi"),                       # wrong language
        vid(6, audio_language=None, title="RAG explained (Telugu)", view_count=90_000),
        vid(7, audio_language=None, title="RAG ఎలా పని చేస్తుంది", view_count=10),  # Telugu script
        vid(8, audio_language=None, title="RAG explained"),  # no evidence of Telugu
        vid(9, video_id="bad id!"),
    ]
    searcher = FakeSearcher(items)
    result = VideoService(searcher).find("RAG basics", "te")
    assert searcher.calls == [("RAG basics telugu", "te", 15)]
    urls = [r.url for r in result.resources]
    assert urls == [f"https://www.youtube.com/watch?v={items[5].video_id}",
                    f"https://www.youtube.com/watch?v={items[0].video_id}",
                    f"https://www.youtube.com/watch?v={items[6].video_id}"]
    first = result.resources[0]
    assert (first.kind, first.language, first.why) == ("video", "te", "ch6, 10 min")
    assert result.considered == len(items)


def test_at_most_two_videos_per_channel_and_english_untagged_allowed():
    items = [vid(i, channel="same", audio_language=None, view_count=100 - i) for i in range(1, 5)]
    items.append(vid(9, channel="other", audio_language="en-US", view_count=1))
    result = VideoService(FakeSearcher(items)).find("RAG", "en", max_videos=5)
    assert [r.why.split(",")[0] for r in result.resources] == ["same", "same", "other"]


def test_query_keeps_language_name_once_and_rejects_unknown_languages():
    searcher = FakeSearcher([])
    VideoService(searcher).find("RAG in Telugu", "te")
    assert searcher.calls[0][0] == "RAG in Telugu"
    with pytest.raises(ValueError, match="unsupported language"):
        VideoService(searcher).find("RAG", "xx")
    with pytest.raises(ValueError):
        VideoService(searcher).find("  ", "te")


# ---- YouTube provider ---------------------------------------------------------------------


def youtube_transport(seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json={"items": [{"id": {"videoId": "abcdefghijk"}},
                                                       {"id": {"kind": "youtube#channel"}}]})
        return httpx.Response(200, json={"items": [{
            "id": "abcdefghijk",
            "snippet": {"title": "RAG in Telugu", "channelTitle": "Vamsi",
                        "description": "x" * 900, "defaultAudioLanguage": "te"},
            "contentDetails": {"duration": "PT18M51S"},
            "statistics": {"viewCount": "82768"},
            "status": {"privacyStatus": "public"},
        }]})
    return httpx.MockTransport(handler)


def test_provider_maps_search_and_details():
    seen: list[httpx.Request] = []
    searcher = YouTubeVideoSearcher(SECRET_KEY, transport=youtube_transport(seen))
    [c] = searcher.search("RAG telugu", "te", 15)
    assert (c.video_id, c.channel, c.duration_seconds, c.view_count, c.public) == (
        "abcdefghijk", "Vamsi", 1131, 82768, True)
    assert len(c.description) == 500
    search_params = seen[0].url.params
    assert search_params["relevanceLanguage"] == "te" and search_params["safeSearch"] == "strict"
    assert seen[1].url.params["id"] == "abcdefghijk"


def test_provider_errors_never_include_the_key():
    def quota(req):
        return httpx.Response(403, json={"error": {"message": "quotaExceeded"}})

    with pytest.raises(YouTubeError) as err:
        YouTubeVideoSearcher(SECRET_KEY, transport=httpx.MockTransport(quota)).search("x", "te", 5)
    assert "quotaExceeded" in str(err.value) and SECRET_KEY not in str(err.value)

    def down(req):
        raise httpx.ConnectError(f"cannot reach {req.url}")

    with pytest.raises(YouTubeError) as err:
        YouTubeVideoSearcher(SECRET_KEY, transport=httpx.MockTransport(down)).search("x", "te", 5)
    assert SECRET_KEY not in str(err.value) and err.value.__cause__ is None


def test_provider_needs_a_key():
    with pytest.raises(YouTubeError, match="YOUTUBE_API_KEY"):
        YouTubeVideoSearcher("").search("x", "te", 5)


# ---- tool and recap template ----------------------------------------------------------------


class AllowYouTube:
    def check(self, url: str) -> CheckedLink | None:
        return CheckedLink(url=url, title="") if url.startswith("https://www.youtube.com/") else None


@pytest.fixture
def c(monkeypatch):
    container = build_container(
        Settings(_env_file=None, mail_backend="fake", repo_backend="memory"),
        links=AllowYouTube(), video_searcher=FakeSearcher([vid(1, title="RAG Telugu")]))
    monkeypatch.setattr(tools, "get_container", lambda: container)
    return container


def test_find_videos_tool(c):
    out = tools.find_videos("RAG", "te")
    assert out["resources"][0]["kind"] == "video"
    assert tools.find_videos("RAG", "xx")["status"] == "error"


def test_find_videos_tool_reports_youtube_errors(c, monkeypatch):
    class Broken:
        def search(self, *a, **kw):
            raise YouTubeError("YouTube API error 403: quotaExceeded")

    monkeypatch.setattr(c.videos, "_searcher", Broken())
    assert tools.find_videos("RAG", "te") == {"status": "error",
                                              "error": "YouTube API error 403: quotaExceeded"}


def test_recap_with_video_resources(c):
    video = tools.find_videos("RAG", "te")["resources"][0]
    action = c.actions.propose_email(OWNER, "session_recap", ["arif@example.com"], {
        "student_name": "Arif", "session_no": 5, "topics": ["Chunking"],
        "next_steps": ["Try the notebook"], "resources": [video]})
    assert f'href="{video["url"]}"' in action.payload.html
    assert "(video)" in action.payload.html
    plain = c.actions.propose_email(OWNER, "session_recap", ["arif@example.com"], {
        "student_name": "Arif", "session_no": 5, "topics": ["Chunking"], "next_steps": ["x"]})
    assert "Resources" not in plain.payload.html
    assert json.dumps(plain.payload.variables)  # stored variables stay JSON-friendly
