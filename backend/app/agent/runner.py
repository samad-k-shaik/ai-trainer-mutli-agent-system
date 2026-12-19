"""CommandRunner: runs one natural-language command through the coordinator agent.

Conversations live in ADK's in-memory session service for now (a follow-up question keeps
its session_id). The user's own words are stored in session state so `propose_email` can
allow addresses that the user typed (CLAUDE.md rule 5).
"""

from __future__ import annotations

from typing import Protocol

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel

from app.config import Settings
from app.core.models import new_id

APP_NAME = "training_assistant"


class CommandResult(BaseModel):
    session_id: str
    command_id: str
    reply: str
    action_ids: list[str]
    tools_used: list[str]


class UnknownConversation(Exception):
    pass


class CommandRunnerPort(Protocol):
    async def run(self, text: str, session_id: str | None = None) -> CommandResult: ...


class CommandRunner:
    def __init__(self, settings: Settings) -> None:
        from app.agent.agent import build_root_agent

        if not settings.google_cloud_project:
            raise RuntimeError("GOOGLE_CLOUD_PROJECT is not set in backend/.env")
        self._owner = settings.owner_id
        self._sessions = InMemorySessionService()
        self._runner = Runner(app_name=APP_NAME, agent=build_root_agent(settings),
                              session_service=self._sessions)

    async def run(self, text: str, session_id: str | None = None) -> CommandResult:
        if session_id:
            session = await self._sessions.get_session(app_name=APP_NAME, user_id=self._owner,
                                                       session_id=session_id)
            if session is None:
                raise UnknownConversation(session_id)
        else:
            session = await self._sessions.create_session(app_name=APP_NAME, user_id=self._owner)
        command_id = new_id("cmd")
        typed_so_far = f"{session.state.get('command_text', '')}\n{text}".strip()
        message = types.Content(role="user", parts=[types.Part(text=text)])

        reply: list[str] = []
        action_ids: list[str] = []
        tools: list[str] = []
        async for event in self._runner.run_async(
            user_id=self._owner, session_id=session.id, new_message=message,
            state_delta={"command_text": typed_so_far, "command_id": command_id},
        ):
            tools += [call.name for call in event.get_function_calls() if call.name]
            for resp in event.get_function_responses():
                data = resp.response if isinstance(resp.response, dict) else {}
                if data.get("action_id"):
                    action_ids.append(str(data["action_id"]))
            if event.is_final_response() and event.content and event.content.parts:
                reply += [p.text for p in event.content.parts if p.text and not p.thought]
        return CommandResult(session_id=session.id, command_id=command_id,
                             reply="\n".join(reply).strip(), action_ids=action_ids,
                             tools_used=tools)
