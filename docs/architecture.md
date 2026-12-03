# Architecture

Current state, with login. This page is updated as the system changes.

Green boxes enforce a rule in code.

## Request path

```mermaid
flowchart LR
    client(["Client"])
    login["POST /auth/login"]
    check["Token check"]
    chat["POST /chat"]
    orders["GET /orders/{id}"]
    cancel["POST /orders/{id}/cancel"]
    agent[["Agent loop"]]
    service["Order service"]
    db[("Postgres")]
    events[("order_events log")]
    memory[("Conversation memory")]

    client -- "email and password" --> login
    login -- "JWT" --> client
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

1. The client logs in with an email and password. The server checks the password hash and returns a signed JWT holding the customer ID, valid for 30 minutes.
2. Every request to `/chat` or to an `/orders` route sends the token. A missing, invalid or expired token gets a 401 before any route code runs.
3. Every route passes the customer ID from the token to the order service, which finds an order only if it belongs to that customer.
4. `/chat` remembers the conversation. Each turn is saved in Postgres by LangGraph under a key built from the customer ID in the token and a conversation ID the client sends back, so a customer can only continue their own conversations.
5. `POST /orders/{id}/cancel` cancels an order only while it is processing. The service locks the order row, so concurrent requests cannot both cancel it or race a shipment. A repeated cancel succeeds without changing anything. A shipped order gets 409, and someone else's order gets 404.
6. Each real cancel adds a row to the append-only `order_events` log (order, customer, action, actor `api` or `agent`, time) in the same transaction as the status change, so neither is saved without the other.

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
    tools -- "lookup_order" --> service
    tools -- "search_help_center" --> knowledge
    knowledge -- "question" --> embed
    service --> db
    knowledge -- "closest chunks" --> db
    agent -.-> langsmith

    classDef enforced fill:#E1F5EE,stroke:#0F6E56,color:#085041
    class service enforced
```

1. `/chat` puts the customer ID from the token into the run configuration. Evals and the terminal set the same value directly. It does not go through the model.
2. The agent node sends a short system prompt, the conversation and two tool definitions to Gemini 3.5 Flash Lite, which replies or requests a tool.
3. `lookup_order` reads the customer ID from `ToolRuntime`, which the model cannot see or change, and the order service returns the order only if it belongs to that customer.
4. `search_help_center` sends the question to the knowledge service, which embeds it with `gemini-embedding-001` and asks Postgres for the chunks closest in meaning, using pgvector's cosine distance. It keeps the best chunk from each of the 3 closest articles and returns that chunk's whole section.
5. The result goes back to the agent node, and Gemini writes the reply.

## Knowledge ingestion

`app.ingest` reads every file in `policies/` and `help_center/` and splits it small-to-big: first into sections at each `##` heading, then each section into pieces of about 40 words. Each piece is embedded with its document and section title and stored in `help_chunks` with a link to its article and the full text of its section. Search matches the precise pieces but sends the agent complete sections. Ingest replaces `help_articles` and `help_chunks` in one transaction, embeds at most 90 texts per minute for the free tier, and runs separately from requests, whenever articles change.

Each agent run is limited to 10 graph steps, and each run can be traced in LangSmith.
