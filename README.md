# InnoValuation

Innovation diagnostic platform built on Amy-Renee's "12 Dimensions of Innovation". See `docs/methodology/` for the scoring rules and `docs/architecture/permissions.md` for who may do what.

## Run it locally

Needs: `uv`, Node 20 with `npm`, Docker with Compose. PDF reports are drawn with WeasyPrint, which needs Pango and HarfBuzz on the machine (on Debian or Ubuntu: `sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`; on macOS: `brew install pango`). Generated PDFs are kept under `backend/var/files/` locally.

```bash
bin/setup        # .env from .env.example, Postgres + Redis in Docker, backend venv, migrations, frontend deps
bin/dev          # API on :8000, Celery worker, Next.js on :3000
```

Then open http://localhost:3000/health (the page calls `GET /api/v1/health`). The first start of the API can take up to a minute; `bin/dev` prints the addresses before it answers.

Without `ANTHROPIC_API_KEY` in `.env` everything that needs the AI is hidden: idea scoring (the Ideas pages and the idea side of the dashboard, targets, history and dimension pages), "What does this mean?" on readiness questions, and AI advice. Readiness, targets, history, PDF reports, the team pages and the admin panel work without it.

Services from `docker-compose.yml`: Postgres on `localhost:5440`, Redis on `localhost:6390`, and Mailpit (the local mail catcher) with its inbox at http://localhost:8025.

## Demo data

With `bin/dev` running, `bin/seed-demo` fills the local stack with a demo company (Northwind Outfitters): five people with different roles, a consultant with access, two readiness results two months apart, four ideas at different stages, dimension importance and targets. It prints the accounts and their password. Accounts are written directly (no email is sent); everything else goes through the API, so every number on screen comes from the scoring engine. `bin/seed-demo --reset` removes the demo company and creates it again. Development only: it refuses to run in any other environment. The four ideas are created either way, but the Ideas pages that show them stay hidden until an AI key is set (above). A walk-through for a demo is in `docs/demo.md`.

## Emails in development

Without `RESEND_API_KEY`, development never sends real email. Every email (sign-up confirmation, password reset, team invitation, consultant access) is delivered to Mailpit instead, and opens there in a new browser tab the moment it is sent, so you can click its link straight away. All of them stay in the inbox at http://localhost:8025. To stop the tabs, put `DEV_EMAIL_OPEN_BROWSER=false` in `.env`. The link is also printed in the worker log, so nothing is lost if Mailpit is stopped. Tests use an in-memory outbox, never touch Mailpit and never open a browser.

Both the API and the Celery worker reload by themselves when backend Python code changes (the worker runs under `watchfiles`), and email templates are re-read on every send. Only `.env` changes need a `bin/dev` restart.

Templates live in `backend/app/emails/templates/`: each email has an HTML version (extending `_layout.html`, with the call to action in `_button.html`) and a plain-text version. Keep the HTML to tables and inline styles, because most email clients ignore stylesheets and strip CSS gradients. Mailpit's HTML Check tab scores how well an email works across clients.

## Git hooks

`bin/setup` turns on the hooks in `.githooks/` (`git config core.hooksPath .githooks`). All checks live in `bin/check`, so you can run them by hand too.

| Hook | Runs | Checks |
|---|---|---|
| `pre-commit` | `bin/check staged` (seconds) | no secrets, `.env` files, keys, conflict markers or files over 1 MB; ruff lint and format and mypy on staged Python; eslint with zero warnings on staged TypeScript; scoring tests when the engine or `dimensions.yml` changes |
| `commit-msg` | `bin/check message` | subject is `type(scope): summary`, at most 100 characters; no co-author or generator lines |
| `pre-push` | `bin/check range` + `bin/check full` (about a minute) | no direct push to `main` (except the first push that creates it on a new remote); pushed commits scanned for secrets and attribution; the scanners' own selftest; lock file in sync; ruff, mypy, all backend tests (Postgres must be up), migrations match models, OpenAPI types current, frontend lint, typecheck, tests and build; `pip-audit` and `npm audit` on production dependencies |
| CI | `.github/workflows/ci.yml` | `bin/check selftest`, then `bin/check range` over the pull request's commits (or the pushed range on `main`), then the same backend and frontend steps as `bin/check full`, as separate workflow steps |

Do not skip them with `--no-verify`. CI repeats the checks, so a skipped hook only moves the failure to CI. `bin/check selftest` feeds the secret, conflict-marker and commit-message scanners known-bad and known-good input, so a change to a pattern or a pipeline cannot silently stop catching things.

## Tests and checks

```bash
bin/test-scoring                                   # scoring engine only, no database, under 10 s
cd backend && uv run pytest                        # full backend suite (needs Postgres from docker compose)
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
cd frontend && npm test && npm run lint && npm run typecheck && npm run check:api
```

After changing any API route or schema, regenerate the contract and the frontend types, then commit `frontend/openapi.json` and `frontend/src/lib/api/schema.d.ts`:

```bash
cd backend && uv run python -m app.openapi_dump > ../frontend/openapi.json
cd frontend && npm run gen:api
```

CI fails when either file is stale. Import API types from `frontend/src/lib/api/types.ts`, never hand-write them.

The backend suite creates a throwaway database per run on the `TEST_DATABASE_URL` server and drops it afterwards. Celery runs eagerly in tests. CI (`.github/workflows/ci.yml`) runs all of the above on every pull request and on every push to `main`.
