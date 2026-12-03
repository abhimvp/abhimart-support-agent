# abhimart support agent

[![tests](https://github.com/abhimvp/abhimart-support-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/abhimvp/abhimart-support-agent/actions/workflows/tests.yml)

A customer support agent for an e-commerce store, built with LangGraph, Gemini, FastAPI and Postgres. All data is synthetic.

The model interprets requests and explains outcomes. Code decides the facts and which actions can run.

## Current state

The agent can look up an order by number through a single tool, using the same service layer as the API.

Each agent run can be traced in LangSmith, showing every model call, tool call, token count and timing.

Customers log in with an email and password and receive a JWT. `POST /chat` and `GET /orders/{id}` require it and only return orders belonging to that customer. The ownership check is enforced in the database query, and the model cannot supply or change the customer. See the [ownership results](docs/agent-runs/004-ownership-check.md) and the [login checks](docs/agent-runs/005-jwt-login.md).

The agent answers questions from abhimart's 5 policies and 27 help articles. They are split into small chunks inside each section and stored in Postgres with embeddings. A search tool matches the chunks and sends the agent the whole section of each of the 3 best articles. This cut tokens by 75% compared with putting every document in the prompt, and found facts buried in long documents that one embedding per article missed. When no article answers a question, it says so instead of inventing a policy. RAG is measured at three layers: retrieval metrics, a calibrated faithfulness judge, and end-to-end answers. See the [retrieval results](docs/agent-runs/009-retrieval.md) and the [faithfulness fix](docs/agent-runs/012-faithfulness-fix.md).

Customers can cancel an order that has not shipped with `POST /orders/{id}/cancel`. The order service enforces the rules: only the customer's own processing orders, a row lock against concurrent requests, and safe retries. Every cancel is written to an action log in the same transaction. The agent remembers each conversation in Postgres, keyed by the logged-in customer, so one customer can never continue another's. The agent cannot cancel yet; its eval cases already grade the database state after each run, so an agent claiming "cancelled" is checked against what really happened.

API tests for login, order ownership and cancelling run on every code change in GitHub Actions, against a fresh database built from the migrations. They make no model calls.

**Known limits:** each chat message starts a new conversation, and tokens cannot be revoked before they expire.

See the [current architecture](docs/architecture.md).

## How it has evolved

| Run | Layer | Problem found | Change | Result |
| --- | --- | --- | --- | --- |
| [001](docs/agent-runs/001-first-agent.md) | Tools and identity | The agent can read any customer's order | Found here, fixed in run 004 | 1 of 3 manual requests exposed another customer's address |
| [002](docs/agent-runs/002-baseline-evals.md) | Evaluation | No repeatable way to measure behavior | Added a 10-case eval suite with code-based checks | Baseline: normal requests 12/12, data protection 0/8 |
| [003](docs/agent-runs/003-before-login-baseline.md) | Evaluation | Tests could not say who was asking, so a fix that blocked everyone would have passed | Each case acts as a specific customer, with owner and anonymous cases added | Baseline before login: owner access 6/6, data protection 0/12 |
| [004](docs/agent-runs/004-ownership-check.md) | Tools and identity | Any customer could read any order | Ownership enforced in the query, with identity hidden from the model | Data protection 0/12 to 12/12, owner access stayed 6/6 |
| [005](docs/agent-runs/005-jwt-login.md) | API and auth | The API had no login, so `/chat` had no customer and `/orders` returned any order | JWT login, with both routes passing the token's customer to the ownership check | 11/11 API checks passed, including 404 for other customers' orders and 401 without a valid token |
| [006](docs/agent-runs/006-before-policies.md) | Knowledge | The agent has no access to store policies | Added policy documents and policy eval cases, before any fix | Policy answers 0/10: the agent invented confident wrong policies, such as a 15% restocking fee instead of 12% |
| [007](docs/agent-runs/007-policies-in-prompt.md) | Knowledge | Invented policies | Policies loaded into the system prompt, and a stricter check for admitting gaps | Policy answers 0/10 to 10/10 and all 42 runs passed, but tokens per run rose from 307 to 902 |
| [008](docs/agent-runs/008-help-center-in-prompt.md) | Knowledge | Does the prompt approach scale to a realistic help center? | 30 documents in the prompt, plus a distractor article | 26/27 passed, but tokens per run reached 3,057 and the agent mixed up price matching with a nearby article |
| [009](docs/agent-runs/009-retrieval.md) | Retrieval | Every model call carried all 30 documents | pgvector search tool returning the 3 closest articles, instead of the full prompt | Still 26/27, with 75% fewer tokens (3,057 to 763 per run) and correct tool choice in every case |
| [010](docs/agent-runs/010-retrieval-evals.md) | Retrieval | No way to tell retrieval failures from answer failures, and k was a guess | 23 labelled questions scoring search alone, with no chat model | k = 3 chosen: recall 0.93 vs 0.78 at k = 1. A distance cut-off cannot detect unanswerable questions |
| [011](docs/agent-runs/011-faithfulness-judge.md) | Evaluation | Invented policy claims were only caught by guessed phrases | LLM faithfulness judge, calibrated against 20 human-labelled answers | 18/20 at first but lenient on invented refusals. A stricter prompt reached 19/20 with no lenient misses on them |
| [012](docs/agent-runs/012-faithfulness-fix.md) | Generation | The agent invented a price matching policy from a related article | Judge added to agent evals, then a prompt telling the agent to admit gaps | Faithful 11/12 to 12/12, all 27 cases passed, price matching 4/4 across repeats, no over-refusal |
| [013](docs/agent-runs/013-decline-checks.md) | Evaluation | Only one case checked declining, and over-refusal was checked by hand | Cases that should be declined and cases that should be answered, plus a shared rate limiter | Declines 4/4, answers 2/3. The miss is the retrieval gap from run 010, not the prompt |
| [014](docs/agent-runs/014-chunking.md) | Retrieval | One embedding per article hid buried facts and missed every terms of service question | Long documents added, 5 chunking strategies compared, then small-to-big: match 40-word pieces, send their whole section | Retrieval hit rate 0.82 to 1.00. Agent 4/7 to 7/7 on long documents and Canada, with 38% fewer tokens. One new price matching miss |

## Run it

Requires Docker, uv and a Gemini API key.

    cp .env.example .env
    docker compose up -d --wait
    uv run alembic upgrade head
    uv run python -m app.seed
    uv run python -W ignore -m app.agent "Where is my order 1043?" 1001

To use the API, start it with `uv run fastapi dev app/main.py`, open http://127.0.0.1:8000/docs, click **Authorize** and log in as `asha@example.com` with password `asha-dev-pass`. These are sample accounts from the seed script.

See [docs/commands.md](docs/commands.md) for every command and what it does.
