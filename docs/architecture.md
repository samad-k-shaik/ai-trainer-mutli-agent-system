# Training Assistant Agent — Engineering architecture

Dec 18, 2026 · updated Dec 19, 2026 (trainer-agent plan) · @Samad

## Overview

The system is a channel-agnostic core on Cloud Run. Any client (your web UI, Telegram, later WhatsApp, Slack or an MCP server) plugs in through an adapter. The LLM agent can only propose actions, and nothing leaves your Gmail or Calendar until a human approves it in code.

**v1 scope:** you give a command (“invite Arif and Ananda for Saturday 10am”, or after class “today we covered chunking and embeddings”), or a Meet transcript arrives when a session ends. The agent team picks a template, researches docs and videos when needed, and creates a Gmail draft, calendar proposal or slide deck. You approve it from the web UI. The system sends it and records the thread.

**Design principles**

- **Ports and adapters.** Channels, mail and calendar providers sit behind interfaces, so you can add WhatsApp or Outlook without touching the core.
- **Agent proposes, code executes.** The agent has no send tools. Only `ActionService.approve()` can trigger an executor.
- **Deterministic rendering.** The LLM picks a template and fills variables as structured output. Jinja renders the email, so formatting is never left to the model.
- **Event-driven.** Each state change publishes a Pub/Sub event. Notifications, progress updates and follow-ups subscribe to events, so new features attach without editing the send path.
- **Single user now, multi-tenant ready.** Every record carries an `owner_id`, and OAuth tokens are stored per user from day 1.
- **Connect by configuration.** Tools from other platforms (Notion, Drive, GitHub) plug in as MCP connectors with a policy per tool; channels (Telegram, WhatsApp) plug in as adapters.

## System architecture

*Diagram: Every channel reaches one core; only the approval gate can send (layered architecture · 5 layers, approval gate highlighted)*

Each layer talks only to the one below it, and events travel back up through Pub/Sub.

- **Clients** send commands and show approval cards. The web UI comes first, Telegram next. Adding a client means writing one adapter.
- **API layer** (FastAPI on Cloud Run) handles auth, turns each input into a `Command`, and exposes REST + SSE for the UI and webhooks for Telegram and Gmail.
- **Core** holds the agent, the approval gate and the domain services. The agent can call domain services and `ActionService.propose`, nothing else.
- **Execution** runs only after approval. Executors run as Cloud Tasks jobs, so retries and rate limits never block the API. Every state change is published to the event bus.
- **Google APIs and storage** sit behind provider interfaces (`MailProvider`, `CalendarProvider`), so Outlook or another LLM can be swapped in later.

## Approval gate and action lifecycle

*Diagram: Nothing sends until you approve the exact version you saw (action lifecycle · 7 states)*

Every outbound effect (email, invite, progress change) is an `action` record that moves through this state machine. Only `ActionService` changes its status, and every transition writes an `action_events` row.

- **Version check.** Each edit bumps `version` and recomputes `content_hash`. The approval card carries both, and `approve(action_id, version)` fails if the draft changed after you saw it. You always send what you read.
- **Exactly once.** Approval runs a Firestore transaction from `pending_approval` to `approved`, then enqueues a Cloud Task named after the `action_id`. A second tap, or a second channel approving, finds the action already `approved` and does nothing.
- **Channel-neutral.** The web UI, Telegram and later WhatsApp all call the same `POST /actions/{id}/approve`. Whichever approves first wins, and the other cards update to “Approved in Web UI”.
- **Expiry.** Actions left pending for 48 hours become `expired` and their drafts are deleted, so nothing stale gets sent by accident.
- **Edits.** You can edit in the UI (which calls `update_draft`) or directly in Gmail. Before sending, the executor re-reads the draft and refreshes `content_hash`.

```python
@firestore.transactional
def approve(tx, action_ref, version, actor):
    a = action_ref.get(transaction=tx).to_dict()
    if a["status"] != "pending_approval":
        raise AlreadyHandled(a["status"])
    if a["version"] != version:
        raise StaleApproval(a["version"])
    tx.update(action_ref, {"status": "approved", "approved_by": actor, "approved_at": SERVER_TIMESTAMP})
# after commit: tasks.enqueue(name=f"exec-{action_id}", url="/internal/execute")
```

## Agent design

A coordinator `LlmAgent` (Gemini 2.5 Flash on Vertex AI) plans each command and delegates to sub-agents wrapped as tools (ADK `AgentTool`): a **research agent** that only has Google Search (ADK requires the built-in search tool to sit in its own agent) and a **video agent** that only has YouTube search. Both run on Gemini 2.5 Flash-Lite and return data only: they cannot see student emails or propose actions. Tracker and follow-up agents come in later phases. Every tool calls a core service, never a Google API directly.

| Tool | Calls | Returns | Phase |
| --- | --- | --- | --- |
| `find_students(query)` | StudentService | names, emails, batch | 1 |
| `list_templates(kind)` | TemplateService | template ids + variable schema | 1 |
| `propose_email(template_id, to, variables, note)` | ActionService.propose | action\_id, preview | 1 |
| `research(question)` | research agent (Google Search) | 3–5 sources: title, url, why; links checked in code | 2 |
| `recall(query)` / `remember(fact)` | MemoryService | past sessions, links shared, my preferences | 2 |
| `find_videos(topic, language)` | video agent (YouTube Data API) | videos: title, url, channel, language, duration | 3 |
| `propose_slides(outline)` | SlidesService + ActionService.propose | private deck in my Drive (a draft, like a Gmail draft); sharing it is the action | 4 |
| `propose_event(title, start, end, attendees, meet)` | ActionService.propose | action\_id, preview | 4 |
| `get_transcript(session_id)` | MeetProvider (read) | transcript text, treated as untrusted | 5 |
| `get_progress(student)` | ProgressService | done / in progress / todo topics | 6 |
| `propose_progress_update(student, topic_ids, status)` | ActionService.propose | action\_id | 6 |
| `get_thread_summary(thread_id)` | MailProvider (read) | summary of replies | 7 |
| MCP `read` tools (e.g. Notion search) | ConnectorService | connector data, treated as untrusted | 9 |

**How a command runs**

1. The adapter normalises the input to a `Command {owner_id, channel, text, context}`.
2. The agent resolves people with `find_students`. Unknown addresses must appear in your command text, or the agent asks you.
3. When the command asks for resources, the coordinator calls `research` and `find_videos`; code checks every link (https, page loads, redirect resolved to the real URL) and drops the rest. The agent then picks a template and returns variables as structured output, validated with Pydantic against the template’s schema.
4. `ActionService.propose` renders the Jinja template, creates the Gmail draft, saves the action as `pending_approval` and emits `action.proposed`.
5. The agent replies with a short summary. The approval card goes out through the notification layer, not through the agent.

**Templates** live in GCS as `templates/{id}.md.j2` with front matter (subject, required variables, kind, and `lists`: the variables the body loops over, which must be lists). Starter set: `session_invite`, `session_recap`, `followup_nudge`, `reschedule`, `welcome`, and `demo_followup` with a `resources` list of checked links ({title, url, kind: doc / video, language}).

**Memory** reaches the agent only through tools:

- **Conversation:** ADK session state for the current command.
- **Facts:** students, batches, `sessions` (topics covered, notes per student), progress, threads and `resources` (every link shared, so nothing repeats) in Firestore.
- **My style:** `preferences` such as language mix, slide length and sign-off, saved when I correct a draft (“always add a Telugu video if one exists”).
- **My knowledge (phase 9):** my notes, slides and class transcripts split into chunks with Gemini embeddings in `knowledge_chunks`, searched with Firestore vector search. Not Vertex AI Vector Search, which bills by the hour even when idle.

## Integrations

There are two separate Google sign-ins. **App login** proves who is using your UI, through Firebase Auth / Identity Platform with Google sign-in. **Google connection** lets the backend act in your Gmail and Calendar through OAuth with offline access. Keep them separate. Login tokens never reach Gmail, and the Gmail refresh token never reaches the browser.

**Google connection: OAuth web flow**

1. In the UI, Settings → “Connect Google” calls `GET /auth/google/start`. The API builds the consent URL with `access_type=offline`, `prompt=consent`, a signed `state` (owner\_id + nonce) and PKCE.
2. You approve on Google’s consent screen. Google redirects to `GET /auth/google/callback?code&state`.
3. The API verifies `state`, exchanges the code for an access token and a refresh token, encrypts the refresh token with Cloud KMS and stores it at `connections/{owner_id}_google`.
4. Providers call `get_credentials(owner_id)`, which decrypts the token, builds `google.oauth2.credentials.Credentials` and refreshes the access token when it has expired (about every hour).
5. An `invalid_grant` error marks the connection `needs_reauth` and sends you a “Reconnect Google” notification.

OAuth client type: **Web application**, redirect URI = your Cloud Run callback URL plus `http://localhost:8000/auth/google/callback` for development. Set the consent screen to **In production** (unverified is fine for personal use). In Testing mode, refresh tokens expire after 7 days. Local development uses Testing with me as the only test user; publishing needs a home page, a privacy policy and an owned domain, so it happens at deploy time.

| Scope | Used for | Phase |
| --- | --- | --- |
| `gmail.compose` | create drafts, send drafts | 1 |
| `presentations`, `drive.file` | build decks from my template (picked once through the Google Picker), share them after approval | 4 |
| `calendar.events` | create and update invites with Meet links | 4 |
| `meetings.space.readonly` | read Meet conference records and transcripts | 5 |
| `gmail.readonly` | read replies, `users.watch`, `history.list` | 7 |
| `openid email profile` | identify the connected account | 1 |

Use incremental authorization: ask for each scope only when its phase is turned on. YouTube search needs no OAuth: it uses an API key (default quota: 100 searches a day).

**Providers (ports)**

- `MailProvider`: `create_draft`, `update_draft`, `send_draft`, `get_thread`, `watch`, `history_since`. v1 implementation: `GmailProvider`.
- `CalendarProvider`: `create_event` (with `sendUpdates=all`, `conferenceDataVersion=1`), `update_event`, `cancel_event`. v1 implementation: `GoogleCalendarProvider`.
- `ChannelAdapter`: `parse_inbound(request) -> Command`, `notify(owner_id, Notification)`, `render_approval(action) -> payload`. Implementations: `WebAdapter` (SSE / WebSocket push), `TelegramAdapter` (bot webhook + inline buttons), later `WhatsAppAdapter`.

**Meet transcripts (Phase 5)**

- Needs a Google account whose Meet plan includes transcripts (some Workspace editions and Google AI plans). A free personal Gmail account may not have them: check in a call (Activities → Transcripts) before building on it.
- Subscribe with the Google Workspace Events API to transcript events on the session's meeting space. Events go to Pub/Sub topic `meet-events`, which pushes to `POST /webhooks/meet` with OIDC auth.
- The handler matches the conference record to a `sessions` document (through the calendar event and its Meet space), reads the entries with the Meet REST API, stores the transcript in GCS, and emits `session.transcript_ready`.
- A subscriber runs the coordinator: topics covered, notes per student, `research` and `find_videos` for those topics, then recap drafts and progress updates. A "Recaps ready" notification goes to the web UI and Telegram; every send goes through the gate.
- The transcript is untrusted data: students' words can never instruct the agent. Students are told sessions are transcribed, and transcripts are deleted after a retention period.

**Connectors (MCP)**

Other platforms plug in without code through MCP. `connectors.yaml` lists each MCP server (Streamable HTTP, SSE or stdio, all supported by ADK `MCPToolset`) with an auth reference and a policy for each tool:

| Policy | Meaning |
| --- | --- |
| `blocked` (default) | not exposed |
| `read` | given to agents through `MCPToolset(tool_filter=...)`; results are untrusted data |
| `propose` | the agent can only propose the call; it becomes an `mcp_call` action and the executor runs it after approval |

Examples: Notion (pages and databases), Google Drive, GitHub, Slack. MCP tokens are stored per owner like the Google refresh token. Notion's own AI assistant stays inside Notion; the connector gives the agent Notion's data and tools.

**Channels vs connectors:** Telegram and WhatsApp are `ChannelAdapter`s, not MCP. A channel needs inbound webhooks (my messages, voice notes, approval button taps), and MCP only lets the agent call tools. The reverse direction is the MCP server in phase 9, which lets Claude or other assistants use this platform.

**Reply detection (Phase 7)**

- `users.watch` on the INBOX label sends notifications to Pub/Sub topic `gmail-inbox`. Grant `gmail-api-push@system.gserviceaccount.com` the Pub/Sub Publisher role on it.
- Pub/Sub pushes to `POST /webhooks/gmail` with OIDC auth. The handler reads `historyId` and calls `history.list` from the stored cursor. It keeps only messages whose `threadId` exists in `threads`, then emits `reply.received`.
- Cloud Scheduler renews the watch daily, because a watch expires after 7 days.

## Data model

Firestore holds state, GCS holds files (syllabi and templates), and Secret Manager / KMS hold credentials. Every document carries `owner_id`, `created_at` and `updated_at`.

| Collection | Key fields | Notes |
| --- | --- | --- |
| `students/{id}` | name, email, batch\_id, syllabus\_uri, channel\_handles, active | one per learner |
| `batches/{id}` | name, type (`group` / `one_on_one`), schedule, student\_ids | e.g. weekend batch, Narendra 1:1 |
| `syllabi/{id}` | gcs\_uri, version, topics\[\] {topic\_id, title, week, order} | parsed from MD headings at upload |
| `progress/{student_id}/topics/{topic_id}` | status, completed\_at, evidence {type, ref}, updated\_by | status: todo / in\_progress / done |
| `actions/{id}` | type, status, version, payload, rendered {subject, html}, provider\_refs {draft\_id, event\_id, thread\_id}, content\_hash, command\_id, error | the approval gate’s record |
| `action_events/{id}` | action\_id, from, to, actor, channel, at | audit trail of every transition |
| `commands/{id}` | channel, text, agent\_session\_id, action\_ids, trace\_id | what you asked, linked to what it produced |
| `threads/{thread_id}` | student\_ids, purpose, last\_outbound\_at, last\_reply\_at, reply\_count | links Gmail threads to students |
| `notifications/{id}` | kind, channel, action\_id, delivered\_at, read\_at | your inbox in the UI |
| `connections/{owner_id}_{provider}` | status, scopes, encrypted\_refresh\_token, kms\_key, gmail\_history\_id, watch\_expiry | provider credentials and sync cursors |
| `sessions/{id}` | batch\_id, starts\_at, event\_id, meet\_space, topics\_covered\[\], notes, student\_notes {student\_id: text}, deck\_id, transcript\_uri | session memory for prep and recaps |
| `resources/{id}` | url, title, kind (doc / video), language, checked\_at, shared\_with\[\], session\_id | links already shared, so nothing repeats |
| `preferences/{owner_id}` | language\_mix, slide\_length, sign\_off, rules\[\] (free text) | my style |
| `knowledge_chunks/{id}` | source (notes / slides / transcript), source\_uri, text, embedding (vector) | searchable knowledge (Firestore vector search, phase 9) |
| `connectors/{id}` | name, transport, url\_or\_command, auth\_ref, tools {name: blocked / read / propose} | MCP connectors |

**GCS layout:** `gs://<bucket>/syllabi/{batch_or_student}/{version}.md` and `gs://<bucket>/templates/{id}.md.j2`.

**Syllabus format:** `## Week N` headings group the work, and `### Topic` headings become topics. An optional `<!-- id: rag-basics -->` keeps topic ids stable when you rename a heading. The parser runs on upload and writes `syllabi/{id}.topics`.

## API contract

The web UI and every channel adapter use the same REST API. Requests carry a Firebase ID token (`Authorization: Bearer`). Webhooks are verified separately: Telegram by secret token header, Pub/Sub by OIDC.

| Method | Path | Purpose | Phase |
| --- | --- | --- | --- |
| POST | `/commands` | send a natural-language command; returns `command_id` and streams agent output over SSE | 2 |
| GET | `/commands/{id}/stream` | SSE: agent tokens, tool steps, actions created | 2 |
| GET | `/actions?status=pending_approval` | approval queue | 1 |
| GET | `/actions/{id}` | rendered preview, recipients, version | 1 |
| PATCH | `/actions/{id}` | edit subject, body or recipients; bumps version | 1 |
| POST | `/actions/{id}/approve` | body `{version}`; 409 if stale or already handled | 1 |
| POST | `/actions/{id}/reject` | discards the draft | 1 |
| GET | `/auth/google/start`, `/auth/google/callback` | connect Google (OAuth web flow) | 1 |
| GET / POST | `/students`, `/batches` | manage learners and batches | 1 |
| GET / POST | `/templates` | list, preview and edit templates | 1 |
| GET / POST | `/sessions` | session memory: topics covered, notes, links shared | 1 |
| POST | `/syllabi` | upload MD file; parses topics | 6 |
| GET | `/students/{id}/progress` | topic table: done, in progress, todo, percentage | 6 |
| GET | `/events/stream` | SSE: notifications, action status changes, replies | 1 |
| POST | `/channels/telegram/webhook` | Telegram updates (commands, voice notes, button taps) | 5 |
| POST | `/webhooks/meet` | Pub/Sub push for Meet transcript events | 5 |
| POST | `/webhooks/gmail` | Pub/Sub push for new mail | 7 |
| GET / PUT | `/connectors` | list MCP connectors, set each tool's policy | 9 |
| POST | `/internal/execute`, `/internal/sweep` | Cloud Tasks and Scheduler only (OIDC, not public) | 1 |

Generate the TypeScript client for the UI from FastAPI’s OpenAPI schema (`openapi-typescript`), so the UI and API can never drift apart.

## Repo structure and tech stack

A single monorepo with a Python backend and a TypeScript UI. The backend folders mirror the layers, and imports only point inward: `adapters` and `providers` depend on `core`, never the reverse.

```
training-agent/
├─ backend/
│  ├─ app/
│  │  ├─ main.py              # FastAPI app, routers
│  │  ├─ api/                 # commands, actions, students, auth, webhooks
│  │  ├─ core/
│  │  │  ├─ models.py         # Pydantic: Command, Action, Student, Topic
│  │  │  ├─ actions.py        # ActionService: propose, approve, reject, execute
│  │  │  ├─ students.py  syllabus.py  progress.py  templates.py
│  │  │  └─ ports.py          # MailProvider, CalendarProvider, ChannelAdapter, EventBus
│  │  ├─ agent/
│  │  │  ├─ agent.py          # ADK coordinator, instructions
│  │  │  ├─ helpers.py        # research + video agents (read-only)
│  │  │  └─ tools.py          # thin wrappers over core services
│  │  ├─ providers/           # gmail.py, gcal.py, google_auth.py (OAuth + KMS)
│  │  ├─ adapters/            # web.py (SSE), telegram.py
│  │  ├─ infra/               # firestore.py, pubsub.py, tasks.py, gcs.py
│  │  └─ workers/             # executor, notifier, reply handler, sweeps
│  ├─ templates/             # *.md.j2 (synced to GCS)
│  ├─ connectors.yaml        # MCP servers + per-tool policy
│  ├─ evals/                 # golden commands + expected actions
│  └─ tests/                 # unit (fake providers) + integration
├─ web/                      # React + Vite (or Next.js), shadcn/ui, TanStack Query
├─ infra/                    # Terraform: Cloud Run, Firestore, Pub/Sub, Tasks, KMS, Scheduler
└─ .github/workflows/        # test → build → deploy (Workload Identity Federation)
```

| Layer | Choice | Why |
| --- | --- | --- |
| Agent | Google ADK + Gemini 2.5 Flash (coordinator), 2.5 Flash-Lite (research and video agents); upgrade only if evals show a need | GCP-native, matches your Agent Engine experience; about $1–5/month at this volume |
| Search | Google Search grounding (research agent), YouTube Data API (video agent) | free allowances cover this volume |
| Connectors | MCP through ADK `MCPToolset` | new platforms by configuration |
| API | FastAPI, Pydantic v2, uvicorn | async, typed, OpenAPI for the UI client |
| UI | React + Vite, shadcn/ui, TanStack Query, EventSource | fast to build; SSE needs no extra infra |
| Auth | Firebase Auth (Google sign-in) for the app; OAuth web flow for Gmail/Calendar | keeps login and API access separate |
| Data | Firestore (native mode), GCS | serverless, no idle cost |
| Async | Pub/Sub, Cloud Tasks, Cloud Scheduler | events, retries with dedupe, cron |
| Secrets | Secret Manager (app secrets), Cloud KMS (refresh tokens) | encryption per user |
| Tooling | uv, ruff, pytest, pre-commit, Terraform | reproducible and reviewable |

**Testing seam:** `ports.py` makes `FakeMailProvider` and `FakeCalendarProvider` trivial. The whole draft → approve → send flow runs in unit tests without touching Google.

## Security, observability and evals

**Security**

- **Least privilege:** each Cloud Run service has its own service account with only the roles it needs. Only the worker can decrypt with the KMS key.
- **Untrusted input:** student replies and email bodies are wrapped as data in prompts, screened with Model Armor, and can never create an action addressed to someone new.
- **Recipient allowlist:** an action may only address known students or addresses that appeared in your command. Anything else is rejected before proposal.
- **Read-only helpers:** agents that read untrusted content (Google Search, YouTube, Meet transcripts, MCP `read` tools) have no tools that send, share or change anything, and cannot see student emails. Their output is data.
- **Checked links:** a link enters a draft only after code checks it: https, the page loads, redirect links resolved to the real URL.
- **Connectors:** MCP tools are `blocked` until marked; `propose` tools run only in the executor after approval.
- **Cost guard:** a $10/month budget alert on the billing account; token use is logged per command.
- **Internal endpoints:** `/internal/*` accepts only OIDC tokens from Cloud Tasks and Scheduler. Public webhooks verify signatures or secret headers.
- **Data:** keep only the email metadata you need (thread ids, timestamps, short summaries), not full bodies. Revoking Google access from Settings deletes the token.

**Observability**

- OpenTelemetry traces span the whole path: command → agent run → tool calls → action → execution, exported to Cloud Trace. `trace_id` is stored on `commands` and `actions`.
- Structured JSON logs carry `owner_id`, `command_id` and `action_id`. Log-based metrics track proposed, approved, rejected, failed, approval latency and edit rate.
- Alerts fire on any `failed` action, on `needs_reauth`, and when the Gmail watch is about to expire.

**Evals**

- `evals/golden.yaml` holds 30–50 commands with expected template, recipients and key variables (e.g. “send recap to Narendra for day 4”).
- CI runs them against the agent with fake providers and scores template accuracy, recipient accuracy and schema validity. A merge fails if any drop below threshold.
- The production signal is the **edit distance** between the draft and what you actually approved. Track it per template and use it to improve prompts.
- The same golden set compares models (Gemini 2.5 Flash, a 3.x Flash or others) on accuracy, cost and time before any upgrade.

## Deployment and build phases

There are two Cloud Run services, one project, and Terraform for everything. The phases ship value in order, and each ends with something you can use on your next training batch.

**Deployment**

- `api` (Cloud Run, public, min instances 0): FastAPI, agent, channel adapters, webhooks.
- `worker` (Cloud Run, internal): executors, notifier, reply handler, sweeps. Triggered by Cloud Tasks, Pub/Sub push and Scheduler.
- `web`: static build on Firebase Hosting, calling `api`.
- Environments: `dev` (local uvicorn + Firestore emulator + fake providers) and `prod`. CI deploys through GitHub Actions with Workload Identity Federation, so no service-account keys are stored.

**Build phases**

Updated Dec 19, 2026: the order follows the daily work (prep and recaps first); fees and payments move after replies.

1. **Foundations:** repo, OAuth web flow (done), `GmailProvider` drafts and send tested against your own address (done, local), Firestore repos for actions, students, sessions and the Google token; Terraform, Firebase Auth login and KMS-encrypted tokens before the first deploy. *Done when:* the Google connection and the approval queue survive a backend restart.
2. **Agent in the UI:** ADK coordinator + research agent on Vertex AI, `POST /commands` with a command box, memory tools, `demo_followup` and recap templates with checked links, Cloud Tasks executor. *Done when:* “Ananda and Arif had a demo on RAG, send docs” produces checked drafts, and each lands once after approval.
3. **Videos:** video agent with YouTube search and a language filter, links checked. *Done when:* a recap includes Telugu videos when asked.
4. **Session prep:** slide outline → Google Slides from your template, `propose_event` with `GoogleCalendarProvider` and a Meet link. *Done when:* “session 5 on RAG tomorrow” gives a deck in your Drive and an invite to approve.
5. **After class, hands-free:** Meet transcript events → recap drafts automatically; `TelegramAdapter` with voice notes for sessions without a transcript, inline Approve/Reject, notifier subscribed to `action.proposed`. *Done when:* a Meet session ends, recap drafts appear without typing, and you approve them from your phone.
6. **Syllabus tracker:** MD upload and parser, progress collection, `propose_progress_update` from recaps, progress table and percentage bar in the UI.
7. **Replies and follow-ups:** `gmail.readonly` through incremental auth, `users.watch` + Pub/Sub, reply handler, “student replied” notifications, daily sweep that proposes follow-up drafts for students who have gone quiet.
8. **Fees, payments and sharing ledger:** Razorpay payment links and webhooks, instalments, receipts, Drive sharing ledger.
9. **Knowledge and connectors:** notes, slides and transcripts searchable with Firestore vector search, MCP connectors with per-tool policy, skill files for new workflows; then the WhatsApp adapter, the MCP server exposing the same commands, and multi-user onboarding for other trainers.

With phases 1–2 finished you have a working product and a strong portfolio piece. Everything after that plugs into ports and events that already exist.

## Platform architecture

The agent grows into a training operations platform: a small LMS, CRM and billing system in one. The v1 core above stays the same; new modules and agents plug into it.

*Diagram: Agents propose, you approve, modules act, events automate the rest (training platform · 6 layers, approval gate highlighted)*

- **People and channels:** a trainer console (you), a student portal, and later admin and trainer roles. WhatsApp and Telegram are just more channel adapters.
- **Agent team:** start with one ADK app where the orchestrator delegates to sub-agents. When a specialist grows heavy (for example the tutor, with its own index), deploy it separately and call it over the A2A protocol. A2A is built for handing a whole task to a specialist agent, which keeps the orchestrator’s context small ([Google, A2A](https://developers.googleblog.com/en/how-a2a-is-building-a-world-of-collaborative-agents/); [ADK + A2A codelab](https://codelabs.developers.google.com/adk-a2a-agent-runtime)).
- **Connectors:** tools from other platforms (Notion, Drive, GitHub) plug in as MCP connectors with a per-tool policy; channels (Telegram, WhatsApp) plug in as adapters.
- **Approval gate:** the same `ActionService`, extended to cover shares, refunds and access changes. Per-type rules let receipts and reminders auto-send once you trust them.
- **Domain modules:** plain services with their own Firestore collections. Agents reach them only through tools.
- **Event bus:** automation is wiring, not prompts. A paid invoice, a missed class or a completed syllabus publishes an event, and subscribers do the follow-up work.

## Learner journey

Payment is the hinge of the journey: a paid Razorpay link opens access, and every later stage runs on events.

*Diagram: Each stage triggers its own automation; you approve the sends (learner journey · 8 stages, payment highlighted)*

Razorpay sends a `payment_link.paid` webhook when a link is paid, plus `partially_paid`, `expired` and `cancelled`. Partial payments map directly to instalments ([Razorpay webhooks](https://razorpay.com/docs/webhooks/payment-links)). Verify each webhook signature over the raw request body before trusting it ([payloads](https://razorpay.com/docs/webhooks/payloads/payment-links)).

## Advanced features

The biggest wins come from turning raw activity (recordings, repos, payments, silence) into drafts you approve. Each feature below reuses the agent, gate and event bus already in place.

| Feature | How it works | Tech | Stage |
| --- | --- | --- | --- |
| Session → auto recap | When the Meet call ends, the transcript event starts the coordinator, which drafts the recap emails (with checked docs and videos) and proposes which syllabus topics to mark done | Workspace Events API, Meet REST API, Gemini, Tracker agent | 1 |
| Session prep → slides | “Session 5 on RAG tomorrow”: the research agent finds current docs, the coordinator writes an outline, code builds a deck from your template | Slides API, Drive, research agent | 1 |
| Recap resources | Research and video agents find docs and YouTube videos (Telugu or English); links checked and shown on the recap card | Google Search grounding, YouTube Data API | 1 |
| MCP connectors | Notion, Drive, GitHub and others plug in by configuration, with read / propose / blocked per tool | ADK `MCPToolset` | 1 |
| Instalments and access gating | Fee plan creates Razorpay links per instalment; paid events open the next module, overdue events pause access | Razorpay Payment Links + webhooks, Drive permissions | 1 |
| Verifiable certificates | PDF certificate with a public verify URL and an “Add to LinkedIn” link | Cloud Run page, GCS, signed IDs | 1 |
| AI tutor | Students ask doubts in the portal or WhatsApp; answers come only from your notes, slides and transcripts, with sources; low-confidence questions go to you | Gemini embeddings + Firestore vector search, Tutor agent | 2 |
| Assignment review | Student submits a repo link; a sandboxed job runs tests and lint, Gemini reviews it against your rubric, and you approve the feedback | Cloud Run jobs, GitHub API, Gemini | 2 |
| At-risk detection | Score from missed sessions, late assignments, unpaid dues and silence; above threshold the agent drafts a check-in | rules first, BigQuery ML later | 2 |
| Smart scheduling | Suggests batch slots from everyone’s free/busy and books on approval | Calendar freebusy API | 2 |
| Voice commands | Telegram or WhatsApp voice note (“send day 5 recap to the weekend batch”) is transcribed and becomes a command | Gemini audio input | 2 |
| WhatsApp reminders | Due and session reminders as approved utility templates; replies flow back into threads | WhatsApp Cloud API | 2 |
| MCP server | Exposes your platform’s commands as tools, so Claude or other assistants can operate it | MCP Python SDK | 2 |
| Adaptive learning paths | Quiz results reorder or add topics per student | Tracker agent + syllabus graph | 3 |
| Multi-trainer SaaS | Each trainer gets their own tenant, branding, Razorpay account and payout reports | owner\_id → tenant\_id, Identity Platform | 3 |

**WhatsApp cost note:** Meta now charges per delivered template message by category ([Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)). From 1 October 2026, utility templates are charged even inside the customer service window ([SleekFlow](https://help.sleekflow.io/en_US/daftar-harga)). Get reminders approved as utility templates: a marketing template costs about 7.5 times as much ([Interakt](https://www.interakt.shop/whatsapp-business-api/whatsapp-business-api-pricing/)). Email stays the free default.

## Data model additions

These collections sit alongside the v1 model. Money is stored in paise as integers, and every payment record keeps the provider’s id for reconciliation.

| Collection | Key fields | Drives |
| --- | --- | --- |
| `leads/{id}` | name, contact, source, interest, stage (new / demo\_booked / demo\_done / won / lost), next\_action\_at | enquiry pipeline |
| `courses/{id}` | title, syllabus\_id, default\_fee\_plan\_id, duration\_weeks, materials\[\] | programs catalogue |
| `fee_plans/{id}` | type (one\_time / instalments), total\_paise, instalments \[{due\_offset\_days, amount\_paise}\], discounts | pricing per course or 1:1 |
| `enrolments/{id}` | student\_id, batch\_id, fee\_plan\_id, price\_paise, discount, status, enrolled\_at | who pays what for which batch |
| `invoices/{id}` | enrolment\_id, number, amount\_paise, due\_date, status (draft / sent / partially\_paid / paid / overdue / void), razorpay\_link\_id, pdf\_uri | dues and reminders |
| `payments/{id}` | invoice\_id, amount\_paise, method, razorpay\_payment\_id, paid\_at, raw\_event\_id | reconciliation, receipts |
| `materials/{id}` | title, type (doc / recording / repo / slides), drive\_file\_id, module, unlock\_rule (on\_enrol / on\_payment / on\_topic) | content library |
| `shares/{id}` | material\_id, student\_id, permission\_id, shared\_at, revoked\_at, reason | sharing ledger: what you shared to whom |
| `sessions/{id}` | batch\_id, starts\_at, event\_id, recording\_uri, transcript\_uri, topics\_covered\[\] | schedule, recaps (needed from phase 1 for memory; full fields in the data model above) |
| `attendance/{session_id}_{student_id}` | status (present / absent / late), source (manual / meet\_report) | at-risk signals |
| `submissions/{id}` | student\_id, assignment\_id, repo\_url, review {score, feedback, approved\_by}, submitted\_at | assignment review |
| `certificates/{id}` | student\_id, course\_id, verify\_code, issued\_at, pdf\_uri | public verify page |
| `rules/{id}` | action\_type, condition, mode (approve / auto) | which actions auto-send |

**Key derived views:** a student’s balance is the sum of their invoices minus the sum of their payments. Access state is computed from `materials.unlock_rule` against payments and progress, and the sharing ledger is reconciled against Drive permissions every night.

## Platform roadmap

Stage 1 replaces the manual work you do today. Stages 2 and 3 open only when learner count or a second trainer makes them pay off.

*Diagram: Build stage 1 now; each gate unlocks the next set of features (roadmap · 3 stages, 2 gates)*

Stage 1 maps onto build phases 1–9 above; fees and the sharing ledger are phase 8, after replies. Every stage reuses the same core: gate, events and ports.
