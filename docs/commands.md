# Commands

Run these from the project root, except the web app commands, which run in `frontend/`.

## First-time setup

| Command | Purpose |
| --- | --- |
| `cp .env.example .env` | Create your local settings file, then add your keys to it |
| `uv sync` | Install the exact package versions from `uv.lock` |
| `docker compose up -d --wait` | Start Postgres and wait until it is healthy |
| `uv run alembic upgrade head` | Create the tables by applying all migrations |
| `uv run python -m app.seed` | Add sample customers, products and orders, and remove their refunds and order events. Safe to run again |
| `uv run python -W ignore -m app.ingest` | Split the policies and help articles into chunks, embed them and store them, replacing what was there. Uses small-to-big by default; `--strategy whole`, `heading`, `fixed120` or `fixed40` stores another strategy for comparison. Embeds one text per chunk, at most 90 per minute |
| `uv run python -W ignore -m app.knowledge_service "Do you ship to Canada?"` | Show which articles search returns for a question, with distances. One embedding request |

## Run the app

| Command | Purpose |
| --- | --- |
| `uv run fastapi dev app/main.py` | Start the API with auto-reload on http://127.0.0.1:8000 |
| `uv run python -W ignore -m app.agent "Where is my order 1043?" 1001` | Ask the agent one question as customer 1001. Leave off the ID to act as a user who is not logged in |

## Web app

Run these in `frontend/`, with the API running. Needs Node.js and pnpm.

| Command | Purpose |
| --- | --- |
| `pnpm install` | Install the exact package versions from `pnpm-lock.yaml` |
| `pnpm dev` | Start the web app on http://localhost:5173. Requests to `/api/...` are forwarded to the API on port 8000, so the page and the API share one origin (no CORS, and the login cookie just works) |
| `pnpm api:types` | Regenerate `src/api/schema.d.ts` from the running API's OpenAPI schema. Run it after any change to a route or response model, and commit the result |
| `pnpm lint` | Check the code with ESLint |
| `pnpm build` | Type-check with TypeScript and build the production files into `dist/` |

Useful pages while the API is running:

| URL | Purpose |
| --- | --- |
| http://localhost:5173/staff | The staff screen: refunds to review and support tickets (log in as Sam, below) |
| http://127.0.0.1:8000/docs | Interactive API documentation |
| http://127.0.0.1:8000/health | Liveness: is the app running? |
| http://127.0.0.1:8000/health/ready | Readiness: can the app reach the database? |

## Logging in

`/chat` and `/orders` need a login. In http://127.0.0.1:8000/docs, click **Authorize** and use one of the sample accounts created by `app.seed`:

| Customer | Email | Password |
| --- | --- | --- |
| 1001 Asha Rao | `asha@example.com` | `asha-dev-pass` |
| 1002 Ben Carter | `ben@example.com` | `ben-dev-pass` |

Staff log in separately, to review refunds over $200. In `/docs`, use the **StaffLogin** option under **Authorize**:

| Staff member | Email | Password |
| --- | --- | --- |
| 1 Sam Lee | `sam@staff.example.com` | `sam-staff-pass` |

The web app's staff screen is at http://localhost:5173/staff. It logs in with `POST /staff/session` (JSON `email` and `password`), which sets its own httpOnly cookie, and `DELETE /staff/session` logs out.

There are two ways to log in. Both give the same 30-minute token, and every protected route accepts either:

| Route | For | What it does |
| --- | --- | --- |
| `POST /auth/login` | API clients and `/docs` | Takes form fields `username` (the email) and `password`, returns the token to send as `Authorization: Bearer ...` |
| `POST /auth/session` | The web app | Takes JSON `email` and `password`, puts the token in an httpOnly, Secure, SameSite=Strict cookie and returns the customer, never the token |
| `DELETE /auth/session` | The web app | Logs out by deleting the cookie |
| `GET /auth/me` | The web app | Returns the logged-in customer, used to stay logged in after a refresh |

`POST /chat` returns a `conversation_id`. Send it back with the next message to continue the same conversation, or leave it out to start a new one.

When the agent wants to cancel an order, the response also has a `pending_action` with the order. Answer it in the same conversation with `confirm` instead of `message`:

| Request body | What happens |
| --- | --- |
| `{"message": "Please cancel my order 1046."}` | The reply asks to confirm, with `pending_action` set |
| `{"confirm": true, "conversation_id": "..."}` | The order is cancelled |
| `{"confirm": false, "conversation_id": "..."}` | The order is kept |
| `{"message": "...", "conversation_id": "..."}` while a cancel is waiting | The order is kept, then the message is answered |

When the customer wants to return items, the agent first shows a return form: `pending_action` has `action: "select_refund_items"` and `items`, every item the customer can return, with the agent's guesses marked `suggested`. Answer it with `selection`, then confirm the summary:

| Request body | What happens |
| --- | --- |
| `{"message": "I want to return the headphones and a t-shirt."}` | The reply asks which items, with the return form in `pending_action` |
| `{"selection": [{"order_id": 1047, "product_id": 4, "quantity": 1, "condition": "opened"}], "conversation_id": "..."}` | The reply is the per-item summary and total, with `pending_action` set to `request_refund` |
| `{"confirm": true, "conversation_id": "..."}` | The refund is saved: approved up to $200, otherwise waiting for staff |
| `{"confirm": false, "conversation_id": "..."}` on the form or the summary | Nothing is refunded |

`condition` is `unopened`, `opened` or `damaged`; `quantity` is 1 to 100, and no more than what is left to return.

Send exactly one of `message`, `confirm` or `selection`. An answer needs a `conversation_id`, and gets a 409 if nothing is waiting or if it does not fit what is waiting (items for a Confirm question, or Confirm for the form).

`POST /chat/stream` takes the same body and streams the reply as Server-Sent Events, which the web app uses:

| Event | Data |
| --- | --- |
| `token` | A piece of the model's reply text, as it is written |
| `done` | The full `/chat` response (`reply`, `conversation_id`, `pending_action`). Its `reply` replaces the streamed text, and for a cancel, the return form or the refund summary it is the question written by code |
| `error` | An answer that `/chat` would refuse with a 409 |

A missing token or an invalid body still gets a 401 or 422 before streaming starts.

`GET /refunds` lists the logged-in customer's refunds, newest first, with each decision and, for a rejection, the reason. `GET /tickets` lists their support tickets, with the answer once a ticket is closed.

## Staff routes

Every staff route needs a staff token. A customer token gets 403, and a staff token gets 403 on customer routes.

| Route | What it does |
| --- | --- |
| `POST /staff/login` | Form fields `username` (the email) and `password`; returns a staff token |
| `GET /staff/me` | The logged-in staff member |
| `GET /staff/refunds` | Refunds waiting for review, oldest first. `?status=approved` or `?status=rejected` for the others |
| `GET /staff/refunds/{id}` | One refund, the history of its orders and the customer's other refunds |
| `POST /staff/refunds/{id}/approve` | Approves a refund that is waiting. 409 if it was already decided |
| `POST /staff/refunds/{id}/reject` | Body `{"reason": "..."}`, 3 to 500 characters, shown to the customer. 409 if it was already decided |
| `GET /staff/tickets` | Open support tickets, oldest first, with the customer's own words. `?status=closed` for closed ones |
| `GET /staff/tickets/{id}` | One ticket |
| `POST /staff/tickets/{id}/close` | Body `{"resolution": "..."}`, 3 to 1000 characters, shown to the customer. 409 if it was already closed |

To try it: as Ben, ask the agent to return the laptop from order 2001 as opened ($791.12, over the limit), then log in as Sam, find it in `GET /staff/refunds` and approve or reject it. Ben sees the result in `GET /refunds`. For a ticket: as Asha, say the laptop from order 1045 broke on day 22 and ask for an exception; Sam sees it in `GET /staff/tickets`.

To create a value for `JWT_SECRET` in `.env`:

| Command | Purpose |
| --- | --- |
| `uv run python -c "import secrets; print(secrets.token_hex(32))"` | Generate a random secret for signing login tokens |

## Tests

| Command | Purpose |
| --- | --- |
| `uv run pytest -v` | Run the API tests. Needs the database running and seeded. Makes no model calls |

The same tests run in GitHub Actions on every code change, using `.github/workflows/tests.yml`.

The web app's lint and build run in GitHub Actions too, using `.github/workflows/frontend.yml`, together with a check that `src/api/schema.d.ts` still matches the backend. If that check fails, run `pnpm api:types` and commit the file.

## Evals

| Command | Purpose |
| --- | --- |
| `uv run python -W ignore -m evals.run` | Run all cases and print results in the terminal |
| `uv run python -W ignore -m evals.langsmith_eval --name my-change` | Run all cases twice and save an experiment in LangSmith named after the change |
| `uv run python -W ignore -m evals.langsmith_eval --categories policy_answers help_center_answers --repeats 1` | Quick check: only some categories, once each, to save Gemini requests |
| `uv run python -W ignore -m evals.langsmith_eval --name my-fix --cases refund-damaged-full refund-asked-again --repeats 1` | Only these cases, by id, e.g. after fixing a few failures. An unknown id stops the run before any model call. Combine with `--categories` to keep cases matching both |
| `uv run python -W ignore -m evals.langsmith_eval --cases refund-damaged-full --dry-run` | List the cases that would run and the number of runs, then stop. No model calls |
| `uv run python -W ignore -m evals.langsmith_eval --name no-memory --categories conversation_memory --no-memory` | Send each turn of a conversation case as a new conversation, to measure the agent without memory |
| `uv run python -W ignore -m evals.calibrate_judge` | Compare the faithfulness judge with the 32 hand-labelled answers in `evals/faithfulness_calibration.json`, printing one line per answer. A model judges evals only after it agrees with them. The judge is `gemini-3.1-flash-lite` (30/30 on 2026-12-09; the 2 answers added after the claims-baseline run are the two it got wrong there), so it uses that model's daily quota, not the agent's |
| `uv run python -m evals.check_claims` | Score the output claim checker (`app/claims.py`) on the hand-labelled replies in `evals/claim_check_set.json`, with no model calls. Lists false alarms (a true reply flagged) and misses |
| `JUDGE_MODEL=gemma-4-31b-it uv run python -W ignore -m evals.calibrate_judge` | The same with another judge model (Git Bash; in PowerShell set `$env:JUDGE_MODEL` first). `JUDGE_MODEL` also picks the judge for the eval runs |
| `GEMINI_MODEL=gemini-3.1-flash-lite uv run python -W ignore -m evals.langsmith_eval --cases ... --repeats 1` | Run the agent on another model, e.g. to iterate without using the main model's quota. The experiment records both models. A result only counts for the model it ran on |
| `uv run python -W ignore -m evals.retrieval_eval` | Score search alone over the stored chunks (hit rate, recall, precision, MRR at k = 1, 3, 5, and words sent). Embeds each question, no chat model. Wait a minute after ingest so both fit in the per-minute limit |

A case can start with history: `"setup": {"refunds": [...], "tickets": [...]}` creates refunds (optionally approved or rejected by staff, with a reason) and tickets (optionally closed with an answer) right after the reset, with the same service functions as the app. See the `false_premise` cases in `evals/cases.json`.

Both eval runners reset the sample orders before each case by re-running the seed, which clears their refunds and order event log, so a cancel or refund in one case never affects the next. Running evals therefore puts the sample orders back to their seeded state.

Each run makes several Gemini requests: the agent's turns plus one faithfulness judge call. Each model has its own free-tier quota (per project, per model), so a judge on another model leaves the agent's 500 requests a day for the agent. `app/llm.py` paces each model below its own per-minute limit; the Gemma models are paced at 8 a minute because they allow only 16K tokens a minute. Refund, cancel and data protection with 2 repeats is 78 runs, a few hundred requests. LangSmith priced that run at $0.12 at paid rates (353k tokens). While iterating, run only the changed cases with `--cases` and 1 repeat; run the categories a step touched at the end of the step; keep 2-repeat full runs for results you record.

`-W ignore` hides harmless warnings from Google's library.

## Database

| Command | Purpose |
| --- | --- |
| `docker compose stop` | Stop Postgres and keep its data |
| `docker compose logs -f db` | Follow the Postgres logs |
| `docker compose exec db psql -U abhimart -d abhimart -c "\dt"` | List the tables |

## Migrations

| Command | Purpose |
| --- | --- |
| `uv run alembic revision --autogenerate -m "describe the change"` | Write a draft migration from model changes. Read it before applying |
| `uv run alembic upgrade head` | Apply all migrations not yet applied |
| `uv run alembic downgrade -1` | Undo the most recent migration |
| `uv run alembic current` | Show which migration the database is on |

## Packages

| Command | Purpose |
| --- | --- |
| `uv add <package>` | Add a dependency and update `pyproject.toml` and `uv.lock` |
