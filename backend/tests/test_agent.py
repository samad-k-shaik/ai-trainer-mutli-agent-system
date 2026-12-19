"""Phase 2 pieces that need no Gemini: research, link re-checks, template, tools, /commands."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agent import tools
from app.agent.runner import CommandResult, UnknownConversation
from app.api.commands import get_command_runner
from app.config import Settings
from app.core.ports import CheckedLink, SearchResult, Source
from app.core.research import ResearchService
from app.core.templates import TemplateValidationError
from app.deps import build_container, get_container
from app.main import app

OWNER = "samad"
GOOD = {"https://docs.example.org/rag": "https://docs.example.org/rag",
        "https://redirect.example.org/abc": "https://real.example.org/guide"}


class FakeLinks:
    def __init__(self) -> None:
        self.checked: list[str] = []

    def check(self, url: str) -> CheckedLink | None:
        self.checked.append(url)
        final = GOOD.get(url)
        return CheckedLink(url=final, title=f"Title of {final}") if final else None


class FakeSearcher:
    def __init__(self, sources: list[Source], summary: str = "- docs are good") -> None:
        self.sources, self.summary, self.questions = sources, summary, []

    def search(self, question: str) -> SearchResult:
        self.questions.append(question)
        return SearchResult(summary=self.summary, sources=self.sources)


def container(links: FakeLinks | None = None):
    return build_container(Settings(_env_file=None, mail_backend="fake", repo_backend="memory"),
                           links=links or FakeLinks())


# ---- research ---------------------------------------------------------------------------


def test_research_keeps_only_checked_links_and_dedupes():
    searcher = FakeSearcher([
        Source(title="langchain.com", url="https://docs.example.org/rag"),
        Source(title="broken", url="https://dead.example.org/"),
        Source(title="redirect", url="https://redirect.example.org/abc"),
        Source(title="dup", url="https://docs.example.org/rag"),
    ])
    result = ResearchService(searcher, FakeLinks()).research("  RAG   basics ")
    assert searcher.questions == ["RAG basics"]
    assert [r.url for r in result.resources] == ["https://docs.example.org/rag",
                                                 "https://real.example.org/guide"]
    assert result.resources[0].title == "Title of https://docs.example.org/rag"
    assert result.dropped == 1


def test_research_needs_a_question():
    with pytest.raises(ValueError):
        ResearchService(FakeSearcher([]), FakeLinks()).research("   ")


# ---- demo_followup and link re-checks ------------------------------------------------------


DEMO = {"student_name": "Arif", "topic": "LangChain RAG",
        "resources": [{"title": "RAG <guide>", "url": "https://redirect.example.org/abc",
                       "why": "start here"}],
        "next_steps": ["Build the ingestion script"]}


def test_demo_followup_rechecks_links_and_uses_final_url():
    links = FakeLinks()
    c = container(links)
    action = c.actions.propose_email(OWNER, "demo_followup", ["arif@example.com"], DEMO)
    assert links.checked == ["https://redirect.example.org/abc"]
    html = action.payload.html
    assert 'href="https://real.example.org/guide"' in html
    assert "RAG &lt;guide&gt;" in html and "start here" in html
    assert "Build the ingestion script" in html
    assert action.payload.subject == "Resources from today's LangChain RAG demo"


def test_demo_followup_refuses_failed_or_unsafe_links():
    c = container()
    bad = {**DEMO, "resources": [{"title": "x", "url": "https://dead.example.org/"}]}
    with pytest.raises(TemplateValidationError, match="failed the check"):
        c.actions.propose_email(OWNER, "demo_followup", ["arif@example.com"], bad)
    js = {**DEMO, "resources": [{"title": "x", "url": "javascript:alert(1)"}]}
    with pytest.raises(TemplateValidationError, match="https url"):
        c.actions.propose_email(OWNER, "demo_followup", ["arif@example.com"], js)
    assert c.actions.list(OWNER) == []


def test_link_templates_need_a_checker():
    c = container()
    c.actions._links = None  # simulate a misconfigured service
    with pytest.raises(TemplateValidationError, match="not configured"):
        c.actions.propose_email(OWNER, "demo_followup", ["arif@example.com"], DEMO)


# ---- agent tools ------------------------------------------------------------------------


@pytest.fixture
def tool_container(monkeypatch):
    c = container()
    monkeypatch.setattr(tools, "get_container", lambda: c)
    return c


def ctx(command_text: str = "", command_id: str = "cmd_test"):
    return SimpleNamespace(state={"command_text": command_text, "command_id": command_id})


def test_propose_email_tool_allows_known_students_and_typed_addresses(tool_container):
    variables = {"student_name": "Ravi", "topic": "RAG"}
    blocked = tools.propose_email("followup_nudge", ["ravi@gmail.com"], variables, ctx("hi"))
    assert blocked["status"] == "error"
    ok = tools.propose_email("followup_nudge", ["ravi@gmail.com"], variables,
                             ctx("send a nudge to Ravi at ravi@gmail.com"))
    assert ok["status"] == "pending_approval"
    action = tool_container.actions.get(ok["action_id"])
    assert action.command_id == "cmd_test" and action.status == "pending_approval"


def test_propose_email_tool_reports_link_failures_to_the_agent(tool_container):
    bad = {**DEMO, "resources": [{"title": "x", "url": "https://dead.example.org/"}]}
    result = tools.propose_email("demo_followup", ["arif@example.com"], bad, ctx())
    assert result["status"] == "error" and "failed the check" in result["error"]


def test_recall_batch_tool(tool_container):
    from datetime import UTC, datetime

    arif = next(s for s in tool_container.students.find(OWNER) if s.name == "Arif")
    tool_container.sessions.record(OWNER, "weekend", datetime(2026, 12, 13, 10, tzinfo=UTC),
                                   title="Session 4", topics_covered=["RAG basics"])
    tool_container.sessions.record(OWNER, "weekend", datetime(2026, 12, 20, 10, tzinfo=UTC),
                                   title="Session 5", topics_covered=["Chunking"],
                                   student_notes={arif.id: "vectors"})
    out = tools.recall_batch("weekend")
    assert out["topics_taught"] == ["RAG basics", "Chunking"]
    assert out["recent_sessions"][0]["title"] == "Session 5"
    assert out["recent_sessions"][0]["student_notes"] == {"Arif": "vectors"}


def test_research_tool_uses_the_service(tool_container, monkeypatch):
    searcher = FakeSearcher([Source(title="d", url="https://docs.example.org/rag")])
    monkeypatch.setattr(tool_container, "research", ResearchService(searcher, FakeLinks()))
    out = tools.research("RAG tutorial")
    assert [r["url"] for r in out["resources"]] == ["https://docs.example.org/rag"]
    assert tools.research("  ")["status"] == "error"


def test_list_templates_shows_link_fields(tool_container):
    demo = next(t for t in tools.list_templates() if t["id"] == "demo_followup")
    assert demo["links"] == ["resources"] and "resources" in demo["required"]


# ---- POST /commands ------------------------------------------------------------------------


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    async def run(self, text: str, session_id: str | None = None) -> CommandResult:
        self.calls.append((text, session_id))
        if session_id == "missing":
            raise UnknownConversation(session_id)
        if text == "boom":
            raise RuntimeError("model unavailable")
        return CommandResult(session_id=session_id or "s1", command_id="cmd_1",
                             reply="2 drafts are waiting for approval.",
                             action_ids=["act_1", "act_2"], tools_used=["research"])


@pytest.fixture
def client():
    runner = FakeRunner()
    app.dependency_overrides[get_container] = lambda: container()
    app.dependency_overrides[get_command_runner] = lambda: runner
    yield TestClient(app), runner
    app.dependency_overrides.clear()


def test_commands_endpoint(client):
    http, runner = client
    r = http.post("/commands", json={"text": "  send docs to Arif  "})
    assert r.status_code == 200, r.text
    assert r.json()["action_ids"] == ["act_1", "act_2"]
    assert runner.calls == [("send docs to Arif", None)]
    assert http.post("/commands", json={"text": "and Ananda", "session_id": "s1"}).status_code == 200
    assert http.post("/commands", json={"text": "x", "session_id": "missing"}).status_code == 404
    assert http.post("/commands", json={"text": "   "}).status_code == 422
    assert http.post("/commands", json={"text": "x" * 4001}).status_code == 422
    failed = http.post("/commands", json={"text": "boom"})
    assert failed.status_code == 502 and "model unavailable" in failed.json()["detail"]
