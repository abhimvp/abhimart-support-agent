# Architecture

Current state, with login and the web app. This page is updated as the system changes.

Green boxes enforce a rule in code.

## Request path

```mermaid
flowchart LR
    client(["Client"])
    login["POST /auth/login<br/>POST /auth/session"]
    check["Token check"]
    chat["POST /chat<br/>POST /chat/stream"]
    orders["GET /orders<br/>GET /orders/{id}"]
    cancel["POST /orders/{id}/cancel"]
    agent[["Agent loop"]]
    service["Order service"]
    db[("Postgres")]
    events[("order_events log")]
    memory[("Conversation memory")]

    client -- "email and password" --> login
    login -- "JWT or cookie" --> client
    client -- "JWT" --> check
    check --> chat
    check --> orders
    check --> cancel
    chat --> agent
    agent --> memory
    orders --> service
    cancel --> service
    agent --> service
    service --> db
    service --> events

    classDef enforced fill:#E1F5EE,stroke:#0F6E56,color:#085041
    class check,service enforced
```

1. The client logs in with an email and password. The server checks the password hash and creates a signed JWT holding the customer ID, valid for 30 minutes. API clients and `/docs` get it from `POST /auth/login` and send it as a Bearer header. The web app uses `POST /auth/session`, which puts it in an httpOnly, Secure, SameSite=Strict cookie: page scripts cannot read it, so an injected script cannot steal it, and other sites cannot make the browser send it. `GET /auth/me` restores the session after a refresh, and `DELETE /auth/session` logs out.
2. Every request to `/chat` or to an `/orders` route sends the token, in the header or the cookie. A missing, invalid or expired token gets a 401 before any route code runs.
3. Every route passes the customer ID from the token to the order service, which finds an order only if it belongs to that customer. `GET /orders` lists that customer's own orders, newest first.
4. `/chat` remembers the conversation. Each turn is saved in Postgres by LangGraph under a key built from the customer ID in the token and a conversation ID the client sends back, so a customer can only continue their own conversations.
5. `POST /orders/{id}/cancel` cancels an order only while it is processing. The service locks the order row, so concurrent requests cannot both cancel it or race a shipment. A repeated cancel succeeds without changing anything. A shipped order gets 409, and someone else's order gets 404.
6. `POST /chat/stream` runs the same turn and sends the reply as Server-Sent Events: `token` events with the model's text as it is written (only the agent node's text, never tool calls or tool results), then a `done` event with the same response `/chat` returns. Both routes share `start_turn` and `finish_turn` in `app/chat.py`, so the confirmation rules cannot differ between them. The web app uses the stream; the evals use `/chat`'s `run_turn`.
7. `/chat` can also return a `pending_action` when the agent wants to cancel an order (see below). The client answers it with `confirm: true` or `confirm: false` instead of a message.
8. Each real cancel adds a row to the append-only `order_events` log (order, customer, action, actor `api` or `agent`, time) in the same transaction as the status change, so neither is saved without the other.

## Web app

```mermaid
flowchart LR
    browser(["Browser<br/>localhost:5173"])
    vite["Vite dev server<br/>React app"]
    api["FastAPI<br/>127.0.0.1:8000"]

    browser -- "page" --> vite
    browser -- "/api/... + session cookie" --> vite
    vite -- "proxy, /api removed" --> api
```

1. `frontend/` is a React and TypeScript app built with Vite. Its main components are `Login`, `Chat` and the `Orders` panel beside the chat.
2. In development, Vite forwards every `/api/...` request to FastAPI with the `/api` prefix removed. The browser only ever talks to one origin, so there is no CORS setup and the session cookie is sent automatically.
3. The API client is typed from FastAPI's OpenAPI schema (`pnpm api:types` writes `src/api/schema.d.ts`), so a field the backend renames or removes fails the TypeScript build. CI also fails if the committed types no longer match the backend.
4. On load the app calls `GET /auth/me`; logging in calls `POST /auth/session`. The app never sees the token.
5. Each chat turn calls `POST /chat/stream` and reads the Server-Sent Events with `fetch`: `token` events are appended to the agent's bubble, and the `done` event replaces it with the final reply and shows Confirm and Keep if a cancel is waiting. Agent replies are rendered as Markdown with `react-markdown`, which does not render raw HTML.
6. After every turn the Orders panel reloads `GET /orders`, so a cancel made through the agent shows up as a database change.

## Inside the agent loop

```mermaid
flowchart LR
    caller(["/chat or evals"])
    agent["agent node"]
    gemini["Gemini"]
    tools["tools node"]
    service["Order service"]
    knowledge["Knowledge service"]
    embed["Embedding model"]
    db[("Postgres + pgvector")]
    langsmith["LangSmith"]

    caller -- "message + customer ID" --> agent
    agent <--> gemini
    agent -- "tool call" --> tools
    tools -- "result" --> agent
    tools -- "lookup_order, list_orders" --> service
    tools -- "search_help_center" --> knowledge
    tools -- "cancel_order" --> service
    knowledge -- "question" --> embed
    service --> db
    knowledge -- "closest chunks" --> db
    agent -.-> langsmith

    classDef enforced fill:#E1F5EE,stroke:#0F6E56,color:#085041
    class service enforced
```

1. `/chat` puts the customer ID from the token into the run configuration. Evals and the terminal set the same value directly. It does not go through the model.
2. The agent node sends a short system prompt, the conversation and four tool definitions to Gemini 3.5 Flash Lite, which replies or requests a tool.
3. `lookup_order` reads the customer ID from `ToolRuntime`, which the model cannot see or change, and the order service returns the order only if it belongs to that customer. `list_orders` reads it the same way and returns a short summary (number, status, date, items, total) of that customer's 10 most recent orders, newest first, for questions like "what did I order recently?". It takes no arguments, so the model has nothing to supply.
4. `search_help_center` sends the question to the knowledge service, which embeds it with `gemini-embedding-001` and asks Postgres for the chunks closest in meaning, using pgvector's cosine distance. It keeps the best chunk from each of the 3 closest articles and returns that chunk's whole section.
5. `cancel_order` is described in the next section.
6. The result goes back to the agent node, and Gemini writes the reply.

## Cancelling through chat

```mermaid
sequenceDiagram
    participant C as Client
    participant API as /chat (run_turn)
    participant G as Agent graph
    participant T as cancel_order
    participant S as Order service

    C->>API: "Please cancel order 1046"
    API->>G: invoke
    G->>T: cancel_order(1046)
    T->>S: look up order (customer from token)
    T-->>G: interrupt(order details)
    G-->>API: paused, state saved in Postgres
    API-->>C: question written by code + pending_action
    C->>API: confirm: true
    API->>G: resume with True
    G->>T: tool runs again from the top
    T->>S: look up again, then cancel (row lock + order_events row)
    T-->>G: "Order 1046 has been cancelled."
    G-->>API: Gemini relays the result
    API-->>C: reply
```

1. `cancel_order` looks the order up first. If it is not the customer's, already cancelled or already shipped, it returns at once with "Nothing was changed" and nothing pauses.
2. For a processing order it calls LangGraph's `interrupt()` with the order details. The graph stops, the checkpointer saves its state, and `run_turn` in `app/chat.py` turns the interrupt into a `pending_action` plus a fixed question: "Cancel order 1046 (2 x Ridge Trail Backpack, total $118.00)? This cannot be undone. Choose Confirm to cancel it or Keep to keep it." The model does not write this text.
3. `confirm: true` resumes the graph with `True`. The tool node runs again from the top, so the order is checked again before the service cancels it. `confirm: false` resumes with `False`, and the tool returns that the customer kept the order.
4. A typed message while a cancel is waiting first resumes with `False`, so the order is kept, and then the message is answered normally. Text can never confirm a cancel, however it is worded.
5. `confirm` with nothing waiting gets a 409.

## Knowledge ingestion

`app.ingest` reads every file in `policies/` and `help_center/` and splits it small-to-big: first into sections at each `##` heading, then each section into pieces of about 40 words. Each piece is embedded with its document and section title and stored in `help_chunks` with a link to its article and the full text of its section. Search matches the precise pieces but sends the agent complete sections. Ingest replaces `help_articles` and `help_chunks` in one transaction, embeds at most 90 texts per minute for the free tier, and runs separately from requests, whenever articles change.

Each agent run is limited to 10 graph steps, and each run can be traced in LangSmith.
