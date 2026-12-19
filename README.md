# Training Assistant Agent

An AI agent that runs trainings end to end: it drafts invites, recaps and follow-ups from templates, waits for approval, sends through Gmail and Calendar, and tracks each learner's progress against a Markdown syllabus.

**Design highlight:** the LLM can only *propose* actions. A versioned, exactly-once approval gate in plain code is the only path to sending.

Stack: Google ADK + Gemini on Vertex AI · FastAPI on Cloud Run · Firestore · Pub/Sub · Cloud Tasks · Gmail and Calendar APIs (OAuth) · React UI.

See [`plan.md`](plan.md) for the plan and build order, and [`docs/architecture.md`](docs/architecture.md) for the full design.

## Quick start
```bash
cd backend
cp ../.env.example .env
uv sync
uv run pytest
./scripts/firestore_emulator.sh   # optional, another terminal: REPO_BACKEND=firestore keeps data across restarts
uv run uvicorn app.main:app --reload --port 8000

# in another terminal: the web UI on http://localhost:5173
cd web
npm install
npm run dev
```

## Status
- [x] Core domain: actions state machine, templates, students (in-memory)
- [x] Google OAuth web flow + Gmail drafts (works locally; token kept in memory until the Firestore store lands)
- [ ] ADK agent wired to Vertex AI
- [x] Web UI: approval queue, preview/edit/approve, compose, students, templates (see [`web/`](web/README.md))
- [ ] Research + YouTube videos with checked links, session prep with Google Slides, Meet transcript → automatic recap drafts
- [ ] Telegram (voice notes), Calendar, syllabus tracker, replies, fees and payments
- [ ] Memory and knowledge search (Firestore), MCP connectors (Notion, Drive, GitHub, ...)
