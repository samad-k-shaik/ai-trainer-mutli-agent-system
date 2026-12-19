# Work log

Newest first. The plan and build order live in [`plan.md`](../plan.md); this file records what was done, what is blocked, and where to pick up.

---

## 2026-12-20 (Sat)

### Done
**Phase 1: Foundations (complete)**
- Firestore storage for actions, students and the Google connection, on the local Firestore emulator (`REPO_BACKEND=firestore`). Approval stays exactly once (Firestore transaction). Real cloud Firestore is refused until refresh tokens are KMS-encrypted (CLAUDE.md rule 6). PR #1.
- Session memory: Sessions page to record each class (batch, date, title, topics, notes per student). PR #2.
- Students form: add, edit, deactivate; inactive students can't be emailed. PR #2.

**Phase 2: Agent in the UI (code complete, blocked live)**
- Coordinator agent (ADK) with tools `find_students`, `list_templates`, `recall_batch`, `research`, `propose_email`. PR #3.
- Research helper with two modes: `grounded` (live Google Search) and `suggested` (model proposes official links). Every link is checked in code.
- Link checker: https on 443 only, public IP addresses only, every redirect hop re-checked, page must load; links re-checked when a draft is proposed.
- `demo_followup` template; `POST /commands` and a command box on the approval queue page.

**Phase 3: Videos (code complete, YouTube works live)**
- `find_videos(topic, language)` on the YouTube Data API: public, 2 min to 3 h, language match (audio language or title/script), most watched first, max 2 per channel. Live check passed for Telugu, English and Hindi. PR #4.
- Fixed: `session_recap` put an unchecked `recording_link` into an `href`; it now uses the checked `resources` list.

**Phase 4: Session prep (code complete, live test pending)**
- Calendar invites as a `calendar_event` action: created only after approval, with a Meet link and invites; event id derived from the action id so retries never duplicate. PR #5.
- Slides: model writes an outline; code copies "Training Assistant – slide template" (created once by the app, `drive.file` scope) and fills it; decks stay private; sharing is a `share_deck` action that needs approval.
- Approval page labels for invites and shares; Edit only for emails.

**Google Cloud setup (project `apt-hold-516718-q3`)**
- Turned on: Vertex AI, Budgets, YouTube Data, API Keys, Calendar, Slides, Drive APIs.
- Created a YouTube API key restricted to `youtube.googleapis.com`, saved only in `backend/.env` (git-ignored).
- Installed the Firestore emulator (`./backend/scripts/firestore_emulator.sh`).

**Tests at end of day:** 106 passed offline (11 skipped), 13 passed on the Firestore emulator, UI build and lint clean.

### Found
- Gemini 2.5 models are closed to new projects: switched to `gemini-3.5-flash-lite` (coordinator) and `gemini-3.1-flash-lite` (research helper).
- **Vertex AI Gemini refuses free-trial billing accounts** ("Access requires an eligible paid billing account"). One tiny call worked, then all calls were refused.
- Local Application Default Credentials have no quota project; the app sets `GOOGLE_CLOUD_QUOTA_PROJECT` for itself instead of changing the machine-wide login.
- The `gcloud` account on this machine can use the project but can't see its billing account.

### Blocked / waiting on Samad
1. **Billing upgrade not active yet.** The project is linked to billing account `0184E5…`; after the upgrade, Gemini still returned 403 for 5+ minutes. Check that this exact account is upgraded (no "Free trial" banner), linked to the project, and has no pending payment verification.
2. **Budget alert ($10/month)** to create in the console on that billing account.
3. **New Google permissions:** add `calendar.events`, `presentations`, `drive.file` under Google Auth Platform → Data access, then **Connect Google** again (tick every box).
4. **Real students:** add Ananda, Arif and others with real emails; deactivate the `@example.com` samples.
5. **Meet transcripts:** in the next Meet call, check Activities → Transcripts (decides how Phase 5 gets the transcript).

### Next (tomorrow)
1. Once billing works: switch `RESEARCH_MODE=grounded`, run the agent live with throwaway data, then hand over the command box.
2. Once Google is reconnected: live test of slides (deck in Drive) and a calendar invite addressed only to Samad.
3. Merge PRs in order: #1 → #2 → #3 → #4 → #5.
4. Start Phase 5: after class, hands-free (Meet transcript → recap drafts; Telegram voice notes as fallback).

---

## 2026-12-19 (Fri)

### Done
- Ran backend and UI locally; assessed progress (about 20% of v1).
- Google OAuth: consent screen (Testing, Samad as test user), Web OAuth client, `.env` filled; fixed `redirect_uri_mismatch` (trailing dot in the URI). Gmail connected; a real draft was created and sent through the approval gate.
- Fixed: email subjects were HTML-escaped (`vLLM&#39;s`); subjects are now plain text on one line. Tests no longer read the developer's `.env`.
- Planned the trainer-agent platform (research and video agents, slides, Meet transcript recaps, memory, MCP connectors, channel adapters) and wrote it into `plan.md`, `CLAUDE.md` and `docs/architecture.md`.
- Estimated running cost: about $1–5/month at current volume.
- Pushed the repo to GitHub: `samad-k-shaik/ai-trainer-mutli-agent-system`.

---

## Local setup reminder
```bash
cd backend && ./scripts/firestore_emulator.sh        # terminal 1: Firestore emulator on :8085
cd backend && uv run uvicorn app.main:app --reload --port 8000   # terminal 2
cd web && npm run dev                                 # terminal 3: http://localhost:5173
```
After a backend restart the Google connection stays (it's in the emulator). If the emulator was force-stopped, Connect Google again.
