# Web UI

React + Vite, shadcn/ui (Tailwind v4), TanStack Query, React Router.
Screens: approval queue, action preview/edit/approve/reject, compose (template form), students, templates, settings (Connect Google).

## Run
```bash
# backend first, in another terminal: cd backend && uv run uvicorn app.main:app --reload --port 8000
cd web
npm install
npm run dev        # http://localhost:5173
```
The browser calls `/api/*`, and Vite proxies it to FastAPI on `:8000` (see `vite.config.ts`), so the backend needs no CORS setup. For a production build, set `VITE_API_BASE_URL` to the API's URL.

## API types
`src/api/schema.d.ts` is generated from FastAPI's OpenAPI schema. Regenerate it after changing an endpoint, with the backend running:
```bash
npm run gen:api
```
It runs through `npx` because `openapi-typescript` declares a peer dependency on TypeScript 5, and this app uses TypeScript 7.

## Layout
- `src/api/` typed client (`openapi-fetch`) and TanStack Query hooks
- `src/pages/` one file per screen
- `src/components/ui/` shadcn components (generated: add more with `npx shadcn@latest add <name>`)

## Notes
- The UI only proposes, edits, approves and rejects through the API. Approve sends the version on screen. If the draft changed in the meantime, the API answers 409 and the page reloads it.
- The queue polls every 5 s until `GET /events/stream` (SSE) exists.
- Emails are previewed in a sandboxed iframe with no scripts.
