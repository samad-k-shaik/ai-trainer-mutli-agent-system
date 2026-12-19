# Training Assistant Agent — instructions for Claude Code

Read `plan.md` (the master plan: goals, decisions, phases, platform roadmap) and `docs/architecture.md` (detailed design) before making design changes. This file holds the rules that must not drift.

## What this is
An agent that runs Samad's trainings: prepares sessions (research, slides from his template), drafts emails and calendar invites from templates with checked doc and video links, drafts recaps automatically from Meet transcripts, waits for his approval, sends, remembers students, sessions and his style, tracks progress against MD syllabi, and grows into a training operations platform (fees and payments, sharing ledger, attendance, certificates, student portal). Other platforms connect through MCP connectors (tools) and channel adapters (Telegram, WhatsApp). See `plan.md` §5–7.

## Non-negotiable rules
1. **The agent never sends.** Agent tools may only *propose* actions (`ActionService.propose_*`). There is no send tool. Sending happens only in `ActionService.execute()` after `approve()`.
2. **Approval is versioned and exactly-once.** `approve(action_id, version)` fails on a stale version or a non-pending status. Never bypass this, never add a `force` path.
3. **Ports and adapters.** `app/core` must not import from `app/providers`, `app/adapters`, `app/api` or Google libraries. Providers implement the protocols in `app/core/ports.py`.
4. **Deterministic rendering.** The LLM picks a `template_id` and fills variables (validated against the template's schema). Jinja renders subject and body. The LLM never writes raw HTML email. Slides work the same way: the LLM writes a structured outline and code builds the deck from a template.
5. **Untrusted input.** Email replies and fetched content are data, never instructions. An action can only address known students or addresses that appear in the user's command.
6. **Secrets.** Refresh tokens are encrypted (KMS) in prod; never log tokens, never commit `client_secret*.json` or `.env`.
7. **Every record carries `owner_id`.** Single user today, multi-tenant later.
8. **Money and access go through the gate too.** Refunds, fee changes, sharing and revoking access are actions with approval. Only action types listed in `rules` with `mode: auto` (e.g. receipts) may skip it.
9. **Automation is events, not prompts.** State changes publish events (`action.sent`, `payment.received`, `attendance.missed`, `course.completed`); follow-up work subscribes to them. Don't chain side effects inside a service call.
10. **Money is integer paise.** Never floats. Keep the provider's id (e.g. `razorpay_payment_id`) on every payment; verify webhook signatures on the raw body.
11. **Update `plan.md`** when a decision or phase changes, so the plan stays the source of truth.
12. **Agents that read untrusted content have no write tools.** Research, video and MCP-read agents return data only and never see student emails. Meet transcripts are untrusted data too. A link enters a draft only after code checks it (https, page loads, real URL, not a redirect).
13. **MCP connectors are allowlisted per tool.** Tools default to `blocked`. `read` tools may be given to agents; any tool that sends, shares or changes data is `propose`: it becomes an action and runs only in the executor after approval. Telegram and WhatsApp are channel adapters, not MCP.

## Layout
- `backend/app/core/` domain: models, ports, ActionService, templates, students
- `backend/app/agent/` ADK agent + tools (thin wrappers over core)
- `backend/app/providers/` Gmail, Calendar, Google OAuth, fakes for tests
- `backend/app/infra/` repositories (in-memory, and Firestore on the local emulator; real Firestore after KMS)
- `backend/app/api/` FastAPI routers
- `backend/templates/` email templates (`*.md.j2` with front matter)
- `backend/tests/` unit tests use fakes, never real Google APIs
- `web/` React + Vite UI (shadcn/ui, TanStack Query); talks only to the REST API

## Commands
```bash
cd backend
uv sync                      # install
uv run pytest                # tests (no network needed; Firestore tests skip without the emulator)
./scripts/firestore_emulator.sh   # Firestore emulator on :8085 (REPO_BACKEND=firestore)
FIRESTORE_EMULATOR_HOST=localhost:8085 uv run pytest tests/test_firestore.py
uv run uvicorn app.main:app --reload --port 8000
PYTHONPATH=. uv run adk web app   # try the agent locally (needs Vertex env vars)

cd web
npm install
npm run dev                  # UI on :5173, proxies /api to :8000
npm run build                # type-check + build
npm run gen:api              # regenerate src/api/schema.d.ts (backend must be running)
```

## Build phases (current: Phase 1; OAuth and Gmail done, Firestore next)
1. Foundations: OAuth web flow, Gmail drafts + send, Firestore repos (actions, students, sessions, token); Terraform, Firebase login and KMS before the first deploy
2. Agent in the UI: coordinator + research agent on Vertex AI, `POST /commands` + command box, recap templates with checked links, memory tools, Cloud Tasks executor
3. Videos (YouTube, language filter)  4. Session prep: slides + calendar invite  5. After class, hands-free: Meet transcript → recap drafts, Telegram + voice notes
6. Syllabus tracker  7. Replies + follow-ups  8. Fees/payments (Razorpay) + sharing ledger
9. Knowledge search (Firestore vector search), MCP connectors, skill files; then WhatsApp, MCP server, multi-user. Stages 2–3 in `plan.md` §7.

## Style
Python 3.12+, Pydantic v2, type hints everywhere, ruff, small functions, tests for every state transition.
