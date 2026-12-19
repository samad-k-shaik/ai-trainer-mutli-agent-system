# Training Assistant Agent — Master plan

Everything decided so far, in one place. Detailed design (diagrams, tables, API) lives in `docs/architecture.md` and the online doc: https://claude.ai/artifact/PfGtCcrknD85PWmR3gNHDh (the online doc predates the 2026-12-19 trainer-agent update; `docs/architecture.md` is current)

Last updated: 2026-12-19

---

## 1. Goal

Replace the manual work of running trainings (weekend batch, 1:1 project trainings, others) with an automated application:

- I give context ("invite these people", "send a session recap") plus email IDs.
- **Before class** I say "session 5 on RAG tomorrow": it checks what the batch already learned, researches current docs, builds the slides in Google Slides from my template and drafts the invite.
- **After class** it reads the Google Meet transcript automatically when the call ends (or I type or speak what we covered): it saves the session to memory, finds docs and YouTube videos (Telugu or English, as I ask), checks every link and drafts a recap per student.
- The agent picks the right template and writes the draft.
- It shows me the draft and waits; it sends only after I approve.
- It remembers students, sessions, links already shared and my style, and tracks each student's progress against an MD syllabus.
- It suggests and sends follow-ups, and notifies me when a student replies.
- Other platforms plug in by configuration: tools such as Notion, Drive or GitHub through MCP connectors, channels such as Telegram and WhatsApp through adapters.
- Later: fees and payments, what I share with whom, attendance, certificates, a student portal.

It is my own agent on my GCP project, so it replaces a paid general assistant for this work at a few dollars a month. It is also a portfolio project, so it is built code-first, not on a no-code tool.

## 2. Key decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Build approach | Code-first (Python + TypeScript) | Shows real engineering; n8n was considered as a faster option or for plumbing only |
| Cloud | GCP | Matches my Vertex AI / ADK experience |
| Brain | Gemini on Vertex AI via Google ADK | GCP-native; sub-agents now, A2A services later |
| Approval | Agent has **no send tool**; a versioned, exactly-once gate in plain code is the only path to send | Prompt injection or model errors can never send mail |
| Approval surface | Real Gmail drafts + approval card in my UI (Telegram next) | I can edit in Gmail or the UI before approving |
| Rendering | LLM picks template + fills variables; Jinja renders | Formatting never left to the model |
| Agent team | Coordinator + research agent (Google Search) + video agent (YouTube) from the start; slides and email are tools | ADK needs Google Search in its own agent; agents that read the web get no tools that send or change anything |
| Slides | LLM writes a structured outline; code builds Google Slides from my template | Same rule as email: formatting never left to the model |
| Links | Every doc and video link is checked in code (https, public address only, every redirect hop re-checked, page loads) before it goes in a draft; re-checked again when a draft is proposed | No made-up, dead or internal links reach students |
| Research mode | `grounded` (live Google Search, needs a paid account) or `suggested` (model proposes official links from its knowledge; still checked) via `RESEARCH_MODE` | Works on any account; grounded gives fresher links |
| Memory | Facts (students, sessions, links shared), my style and my knowledge (notes, slides, transcripts) in Firestore, searched with Firestore vector search | Vertex AI Vector Search bills by the hour even when idle |
| Connectors | MCP client: servers listed in `connectors.yaml`, each tool marked `read`, `propose` or `blocked` (default) | New platforms (Notion, Drive, GitHub, ...) without code; anything that writes still goes through the gate |
| Channels vs connectors | Telegram and WhatsApp are channel adapters (webhooks), not MCP | MCP lets the agent call tools; it can't receive my messages, voice notes or button taps |
| After-class trigger | Meet transcript event (Google Workspace Events API → Pub/Sub) starts the recap automatically; a voice note or typed summary when there is no transcript | Recaps without typing; transcript text is untrusted data (students' words can't instruct the agent) |
| Models and cost | Gemini 3.5 Flash-Lite for the coordinator, 3.1 Flash-Lite for the research helper (Gemini 2.5 is closed to new projects; 3.5 Flash-Lite costs what 2.5 Flash did); about $1–5/month; budget alert at $10/month. Vertex AI Gemini needs a **paid** billing account: the free trial is refused after a first call (found 2026-12-20) | Upgrade the coordinator to 3.8 Flash only if the eval shows a need |
| Architecture style | Ports and adapters + event-driven (Pub/Sub) | New channels/providers/features plug in without touching the core |
| Hosting | Cloud Run (api + worker), Firestore, GCS, Pub/Sub, Cloud Tasks, Scheduler | Serverless, near-zero idle cost; Cloud Run hosts the webhooks Agent Engine can't |
| Google access | OAuth **web flow** with offline access; refresh token encrypted with KMS | Personal @gmail.com can't use service accounts for Gmail |
| App login | Firebase Auth (Google sign-in), separate from Gmail OAuth | Login tokens never reach Gmail; refresh token never reaches the browser |
| Notifications | Web UI first, Telegram next, WhatsApp later | Telegram is free with inline buttons; WhatsApp needs Meta setup and per-message fees |
| Tenancy | Single user now; every record has `owner_id` | Ready for other trainers later |
| Dev workflow | Scaffold made in chat → build in VS Code with Claude Code | Local OAuth, emulators, tests, git |

## 3. How it works (high level)

```
Clients        Web UI · Telegram (text, voice) · (WhatsApp; MCP server for Claude/CLI later)
                    │  Command {owner_id, channel, text}
API layer      FastAPI on Cloud Run: REST + SSE, channel adapters, webhooks
                    │
Core           Agent team (ADK + Gemini, proposes only)
                 coordinator → research agent (Google Search) · video agent (YouTube)
                 tools: students, memory, templates, slide outline, propose_*
                 connectors: MCP read tools (Notion, Drive, GitHub, ...)
               Approval gate (ActionService)  ← only path to send, share or change
               Domain services (students, sessions, memory, syllabus, progress, templates)
               Notifications (fan-out to channels on events)
                    │  after approval only
Execution      Email · Calendar · Slides share · MCP write tools (Cloud Tasks) · Event bus (Pub/Sub)
                    │
Integrations   Gmail · Calendar · Slides/Drive · YouTube · Vertex AI · Firestore/GCS · MCP servers · (Razorpay, WhatsApp)
```

### Action lifecycle (the approval gate)

`proposed → pending_approval → approved → executing → sent`
side exits: `pending → rejected / expired (48h)`, `executing → failed (retry ×3, then alert)`, `pending → edit → pending (version+1)`

- Approve carries the version I saw; a changed draft can't be approved by an old card.
- Firestore transaction + Cloud Task named after the action id = exactly once, even with double taps or two channels.
- Every transition writes an audit row.

### Google OAuth in one paragraph

"Connect Google" → consent screen (offline access, PKCE, signed state) → callback exchanges the code for access + refresh tokens → refresh token encrypted and stored per user → providers refresh access tokens hourly → `invalid_grant` marks the connection `needs_reauth` and pings me. Consent screen must be **In production** (unverified is fine for personal use), otherwise refresh tokens expire after 7 days. For local dev it stays in **Testing** with me as the only test user: publishing needs a home page, privacy policy and an owned domain, so it happens at deploy time. Scopes added only when needed: `gmail.compose` (P1), `calendar.events`, `presentations` and `drive.file` (P4), `meetings.space.readonly` for Meet transcripts (P5), `gmail.readonly` (P7).

### Replies

Gmail `users.watch` → Pub/Sub topic → push to `/webhooks/gmail` → `history.list` from the stored cursor → keep messages on known threads → `reply.received` event → notify me, update progress, suggest a follow-up. Watch renewed daily by Cloud Scheduler (expires after 7 days).

## 4. Agent: what exists now and what comes next

- Exists: tools `find_students`, `list_templates`, `propose_email`; Google OAuth with Gmail drafts and send (local); the approval queue UI.
- Next tools: `research` (research agent), `recall` / `remember` (memory), `find_videos` (video agent), `propose_slides`, `propose_event`; later `get_progress`, `propose_progress_update`, `get_thread_summary`, MCP `read` tools.
- Templates: `session_invite`, `session_recap`, `followup_nudge` (planned: `demo_followup` with a checked resources list, `reschedule`, `welcome`).
- Guardrails: recipients must be known students or appear in my command; replies are untrusted data.
- 19 tests cover propose, edit, approve, stale version, double approve, reject, failure + retry, expiry, audit, template escaping (HTML body escaped, subject plain text on one line), and the HTTP flow. Tests ignore `.env` and always use fakes.

## 5. Build phases (current: Phase 1)

Updated 2026-12-19: the order follows my daily work (prep and recaps first); fees and payments move after replies.

1. **Foundations** — OAuth web flow (done), Gmail drafts and send to my own address (done, local), Firestore repos for actions, students and the Google token (done, local emulator), `sessions` memory (done), a students form (done); Terraform, Firebase login and KMS before the first deploy. *Done when* the Google connection and the queue survive a backend restart.
2. **Agent in the UI** — ADK coordinator + research agent on Vertex AI, `POST /commands` and a command box, `demo_followup` / recap templates with checked links, memory tools, Cloud Tasks executor. *Done when* "Ananda and Arif had a demo on RAG, send docs" produces checked drafts in the queue, and each lands once after approval.
3. **Videos** — `find_videos` tool on the YouTube Data API (API key restricted to YouTube, free quota; works on the free trial): public, 2 min to 3 h, language match by audio language or title/script, most watched first, max 2 per channel, links built from video ids. Recap and demo templates take video resources. *Done when* a recap includes Telugu videos when I ask for them. **Code done 2026-12-20** (branch `feat/videos`); the agent part waits for Gemini billing.
4. **Session prep** — slide outline → Google Slides from my template, `propose_event` with a Meet link. *Done when* "session 5 on RAG tomorrow" gives a deck in my Drive and an invite to approve. **Code done 2026-12-20** (branch `feat/session-prep`): the app creates "Training Assistant – slide template" in my Drive once (`drive.file` scope only); decks are private copies; sharing a deck is an approved `share_deck` action; invites are `calendar_event` actions created on approval with a Meet link and an event id derived from the action id, so retries never duplicate. Needs Connect Google again (new scopes) and the agent part waits for Gemini billing.
5. **After class, hands-free** — Meet transcript → recap drafts automatically (Workspace Events API + Meet REST API); Telegram adapter with voice notes (Gemini audio) for sessions without a transcript; inline Approve/Reject, live UI updates. *Done when* a Meet session ends and recap drafts appear in the queue without me typing, and I approve them from my phone.
6. **Syllabus tracker** — MD upload + parser, progress table, progress updates proposed from recaps.
7. **Replies and follow-ups** — Gmail watch, reply notifications, daily sweep for quiet students.
8. **Fees, payments and sharing ledger** — Razorpay links and webhooks, instalments, receipts, Drive sharing ledger.
9. **Knowledge and connectors** — my notes, slides and transcripts searchable (Firestore vector search), MCP connectors (Notion, Drive, GitHub, ...), skill files for new workflows; then WhatsApp, the MCP server and multi-user.

## 6. Platform vision (training operations platform)

The agent grows into a small LMS + CRM + billing system. Same core: gate, events, ports.

### Modules

| Module | What it does |
| --- | --- |
| Programs and batches | Courses, group and 1:1 batches, session calendar, clone a batch as a template |
| Learner CRM | enquiry → demo → enrolled → active → completed → alumni; source, goals, notes |
| Fees and payments | Fee plans (one-time, instalments, discounts), invoices, Razorpay UPI links, webhook reconciliation, receipts, dues dashboard |
| Sharing ledger | Every doc, recording, repo or slide shared: to whom, when, access active; auto-share and auto-revoke via Drive API |
| Attendance | Per session, recordings and transcripts linked |
| Progress and assessment | Syllabus tracker, assignments (repo links), quizzes, project reviews |
| Certificates | Auto-issued PDF with public verify link and "Add to LinkedIn" |
| Communication automation | Invites, recaps, reminders, dues, follow-ups, feedback, all through the gate |
| Student portal | Schedule, materials, progress, pay dues, download certificate |
| Insights | Revenue per month/batch, outstanding dues, attendance %, at-risk learners |

### Agent team

Coordinator → Research agent (Google Search: docs, articles) · Video agent (YouTube, language filter) · Comms (email and invite drafts) · Slides (outline → Google Slides) · Billing agent (invoices, dues) · Tracker agent (syllabus, risk) · Tutor agent (answers from my notes, slides and transcripts). Research and video agents come first. Agents that read untrusted content get no write tools. Start as sub-agents in one ADK app; split heavy ones into A2A services later.

### Connecting other platforms

| Kind | Examples | How it connects |
| --- | --- | --- |
| Tools and data the agent uses | Notion, Google Drive, GitHub, Slack | **MCP connector**: add the server to `connectors.yaml` and mark each tool `read`, `propose` or `blocked` (default). Read tools go to the agent; write tools become actions that run only after approval |
| Channels I talk through | Telegram, WhatsApp, web UI | **Channel adapter**: webhook in, notifications and approval buttons out. Written once per channel, because MCP can't receive messages |
| Assistants that use my platform | Claude, other AI apps, a CLI | **MCP server** exposing my commands (pending approvals, propose a recap, ...) |

Connector content is untrusted data, the same as email replies. MCP tokens are stored per owner like the Google token. The Notion connector gives the agent my Notion pages and databases; Notion's own AI assistant stays inside Notion.

### Automation by events

- `payment.received` → share next module's materials + receipt
- `due.passed` → reminder draft for approval
- `attendance.missed` ×2 → at-risk alert + check-in draft
- `course.completed` → certificate + testimonial ask
- Money and access actions (refunds, revoke, fee changes) always go through the gate; low-risk actions (receipts) can be set to auto-send by rule.

### Learner journey

1 Enquiry (form/Topmate → reply + demo slot) → 2 Demo (invite, next-day follow-up) → **3 Enrol and pay** (Razorpay link; paid → access opens) → 4 Onboard (welcome kit, portal login) → 5 Learn (invites, recaps, attendance) → 6 Assess (assignments, quizzes, progress) → 7 Complete (certificate, testimonial) → 8 Alumni (referral code, next-course offer). Always running: dues reminders, at-risk alerts, access paused on unpaid dues.

### Advanced features (researched)

| Feature | Stage |
| --- | --- |
| Session recording → auto recap + progress proposals (Meet transcript + Gemini) | 1 |
| Session prep → slides in Google Slides from my template (research agent + outline) | 1 |
| Recap resources: docs and YouTube videos (Telugu/English), links checked | 1 |
| MCP connectors (Notion, Drive, GitHub, ...) with read / propose / blocked per tool | 1 |
| Instalments + access gating (Razorpay `payment_link.paid` / `partially_paid` webhooks, Drive permissions) | 1 |
| Verifiable certificates | 1 |
| AI tutor grounded on my notes, slides, transcripts (Gemini embeddings + Firestore vector search) | 2 |
| Assignment review: sandboxed tests/lint + Gemini rubric feedback, I approve | 2 |
| At-risk detection (rules first, BigQuery ML later) | 2 |
| Smart scheduling via Calendar free/busy | 2 |
| Voice-note commands (Telegram/WhatsApp, Gemini audio) | 2 |
| WhatsApp reminders as utility templates | 2 |
| MCP server exposing platform commands | 2 |
| Adaptive learning paths | 3 |
| Multi-trainer SaaS (tenants, branding, own Razorpay, payouts) | 3 |

Notes: verify Razorpay webhook signatures on the raw body; store money as integer paise. WhatsApp charges per delivered template; from 1 Oct 2026 utility templates are charged even inside the service window, and marketing templates cost ~7.5× utility — keep reminders as utility; email stays the free default. Check GST registration with a CA as income grows.

### New data (platform)

`leads`, `courses`, `fee_plans`, `enrolments`, `invoices`, `payments`, `materials` (with `unlock_rule`), `shares` (the sharing ledger), `sessions`, `attendance`, `submissions`, `certificates`, `rules` (approve vs auto per action type). Balance = invoices − payments; access computed from unlock rules; sharing ledger reconciled nightly against Drive. Agent memory adds `sessions` (needed from phase 1: topics covered, notes per student), `preferences` (my style), `resources` (every link shared: url, title, kind, language, shared_with), `knowledge_chunks` (my notes, slides and transcripts with embeddings) and `connectors` (MCP servers, auth reference, per-tool policy).

## 7. Roadmap by scale

| Stage | Size | Features | Gate to next |
| --- | --- | --- | --- |
| 1 · Solo trainer | up to 20 learners | Email loop + gate, research links + videos, session prep with slides, memory, Telegram voice, syllabus tracker, replies, fees/instalments/Razorpay, sharing ledger + access rules, knowledge search + MCP connectors, auto recaps, certificates | First batch run fully on the platform |
| 2 · Growing | 20–100, several batches | Student portal, enquiry pipeline, WhatsApp + Telegram, AI tutor, assignment review, at-risk alerts, scheduling, referrals/coupons, MCP server | 100 learners or a second trainer |
| 3 · Institute | 100+, more trainers | Roles, trainer payouts, multi-tenant SaaS, placement module, adaptive paths, analytics, A2A agent services | — |

**Order of work:** phases 1–9 in §5 (agent loop with research → videos → slides → Telegram → syllabus → replies → fees and payments + sharing ledger → knowledge + connectors) → rest of Stage 1 → Stage 2.

## 8. Security, quality, operations

- Least-privilege service accounts; only the worker can decrypt tokens.
- Untrusted input screened (Model Armor); recipient allowlist; `/internal/*` OIDC-only.
- Agents that read untrusted content (web search, YouTube, MCP read tools) return data only and have no tools that send, share or change anything.
- Links are checked in code before they reach a draft: https, the page loads, redirect links resolved to the real URL.
- MCP tools are blocked until I mark them; `propose` tools run only in the executor after approval.
- Cost guard: budget alert at $10/month; token use logged per command.
- OpenTelemetry traces command → agent → action → execution; alerts on failed actions, `needs_reauth`, expiring Gmail watch.
- Evals: 30–50 golden commands scored on template, recipients, schema; production signal = edit distance between draft and what I approved.
- CI: GitHub Actions with Workload Identity Federation; Terraform for all infra.

## 9. Next steps

1. ~~Create the GCP project, OAuth consent screen and Web OAuth client; fill `.env`.~~ Done 2026-12-19: project `apt-hold-516718-q3` on free-trial credits, consent screen in Testing, Web client with redirect `http://localhost:8000/auth/google/callback`. Gmail connected locally with `MAIL_BACKEND=gmail`; a draft was created in Gmail and sent through the gate.
2. ~~Firestore repos for actions, students and the Google token~~ Done 2026-12-20 on the local emulator (`REPO_BACKEND=firestore`): the connection and the queue survive backend restarts. Real Firestore waits for the KMS token cipher. `sessions` memory (Sessions page: topics covered, notes per student) and a students form (add, edit, deactivate; inactive students can't be emailed) done 2026-12-20.
3. Turn on the Vertex AI API, run `gcloud auth application-default login` once, add a $10/month budget alert.
4. Phase 2 code done 2026-12-20 (branch `feat/agent-research`): coordinator agent, research helper, link checker, `recall_batch`, `POST /commands` + command box, `demo_followup`. Blocked for live use until the billing account is upgraded from the free trial (Gemini on Vertex refuses trial accounts).
5. Replace sample students with real ones in Firestore.
