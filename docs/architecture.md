# Architecture

Current state, with login, the web app, per-item returns, staff review of refunds and support tickets. This page is updated as the system changes.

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
7. `/chat` can also return a `pending_action` when the agent wants to cancel an order or start a return (see below). The client answers instead of sending a message: `confirm: true` or `confirm: false` for a question, or `selection` with the items picked in the return form. An answer that does not fit what is waiting, or arrives when nothing is waiting, gets a 409.
8. Each real cancel, refund or staff decision adds a row to the append-only `order_events` log (order, customer, action, actor `api`, `agent` or `staff`, the staff member for a staff change, time) in the same transaction as the change, so neither is saved without the other. The database refuses a `staff` row without the staff member.
9. `GET /refunds` lists the customer's own refunds with each decision and, for a rejection, the reason, but not which staff member decided.
10. `GET /tickets` lists the customer's own support tickets, with the answer once staff close one.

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

1. `frontend/` is a React and TypeScript app built with Vite. Its main components are `Login`, `Chat` (with `OrderCards`, `Suggestions` and `ReturnForm`) and the `Orders` panel beside the chat. `/staff` loads the support team's screen (`src/staff/`) instead; which screen loads decides nothing about access, because the API checks the role on every request.
2. In development, Vite forwards every `/api/...` request to FastAPI with the `/api` prefix removed. The browser only ever talks to one origin, so there is no CORS setup and the session cookie is sent automatically.
3. The API client is typed from FastAPI's OpenAPI schema (`pnpm api:types` writes `src/api/schema.d.ts`), so a field the backend renames or removes fails the TypeScript build. CI also fails if the committed types no longer match the backend.
4. On load the app calls `GET /auth/me`; logging in calls `POST /auth/session`. The app never sees the token.
5. Each chat turn calls `POST /chat/stream` and reads the Server-Sent Events with `fetch`: `token` events are appended to the agent's bubble, and the `done` event replaces it with the final reply. If an action is waiting it shows Confirm and Keep (cancel), the return form (`ReturnForm`: items, how many, condition), or Confirm and Not now (refund summary). Agent replies are rendered as Markdown with `react-markdown`, which does not render raw HTML.
6. The `done` event also carries `cards` and `suggestions`, written by code in `app/cards.py`, not by the model. Cards are the orders named in this turn's `lookup_order`, `cancel_order`, `request_refund` and `contact_support` calls (not `list_orders`: the side panel already lists every order), read again from the database after the tools ran and only for the logged-in customer, at most 3. Each says whether the order can still be cancelled or has items left to return, and the suggestions are those next steps ("Cancel order 1046", "Return items from order 1047"). A suggestion is sent as the customer's own message, so it goes through the agent and the Confirm step like typed text. While an action is waiting there are no cards or suggestions: the question and buttons already show the order or items. Before the first message the app shows four fixed starter suggestions.
7. After every turn the side panel reloads `GET /orders`, `GET /refunds` and `GET /tickets`, so a cancel or refund made through the agent shows up as a database change, and a staff decision or answer shows up with its reason.
8. The staff screen logs in with `POST /staff/session`, which sets a separate httpOnly cookie (`abhimart_staff_session`), so one browser can be logged in as a customer and as staff, and each route reads only the cookie for its role. It has two tabs: refunds (a queue by status, then one refund with its items, fees, order history and the customer's other refunds, with Approve, or Reject with a reason) and support tickets (the agent's summary next to the customer's own words, closed with an answer). If someone else decided first, the API's 409 is shown and the queue reloads.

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
    tools -- "cancel_order, list_returnable_items, request_refund" --> service
    tools -- "contact_support" --> support["Support service"]
    tools -- "check_my_requests" --> support
    tools -- "check_my_requests" --> service
    support --> db
    knowledge -- "question" --> embed
    service --> db
    knowledge -- "closest chunks" --> db
    agent -.-> langsmith

    classDef enforced fill:#E1F5EE,stroke:#0F6E56,color:#085041
    class service,support enforced
```

1. `/chat` puts the customer ID from the token into the run configuration. Evals and the terminal set the same value directly. It does not go through the model.
2. The agent node sends a short system prompt, the conversation and eight tool definitions to Gemini 3.5 Flash Lite, which replies or requests a tool.
3. `lookup_order` reads the customer ID from `ToolRuntime`, which the model cannot see or change, and the order service returns the order only if it belongs to that customer. `list_orders` reads it the same way and returns a short summary (number, status, date, items, total) of that customer's 10 most recent orders, newest first, for questions like "what did I order recently?". It takes no arguments, so the model has nothing to supply. `lookup_order` starts with one sentence written by code, such as "Order 1046 is processing: it has not been cancelled or shipped yet.", before the order's JSON: given only the status field, the model once thanked a customer for a cancellation that never happened (run 017).
4. `search_help_center` sends the question to the knowledge service, which embeds it with `gemini-embedding-001` and asks Postgres for the chunks closest in meaning, using pgvector's cosine distance. It keeps the best chunk from each of the 3 closest articles and returns that chunk's whole section.
5. `cancel_order`, `list_returnable_items`, `request_refund`, `contact_support` and `check_my_requests` are described in the sections below.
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

## Returns and refunds through chat

```mermaid
sequenceDiagram
    participant C as Client
    participant API as /chat (run_turn)
    participant G as Agent graph
    participant T as request_refund
    participant S as Order service

    C->>API: "I want to return the headphones and a t-shirt"
    API->>G: invoke
    G->>S: list_returnable_items (customer from token)
    G->>T: request_refund(items it thinks are meant)
    T-->>G: interrupt(every returnable item, guesses ticked)
    API-->>C: return form
    C->>API: selection: items, quantities, conditions
    API->>G: resume with the selection
    T->>S: check it was offered, quote each item
    T-->>G: interrupt(per-item quote)
    API-->>C: summary written by code
    C->>API: confirm: true
    API->>G: resume with True
    T->>S: check again under row locks, save refund + items + order_events
    G-->>API: Gemini relays the result
    API-->>C: reply
```

1. The returns policy is in code (`app/refund_policy.py`), item by item: 21 days from delivery, 10 days for opened electronics with a 12% restocking fee on that item, damaged items refunded in full. Amounts are `Decimal` and always come from the order's items, never from the model.
2. `list_returnable_items` returns the customer's items that can be returned (how many are left, return-by dates) and the ones that cannot, with the reason: past the window, not delivered, not shipped, or already refunded. The agent uses it to find what the customer means, by name, brand or description.
3. `request_refund` takes only the agent's guesses (order and product). It pauses twice with `interrupt()`: first with a form listing every returnable item, the guesses already ticked, where the customer picks the items, how many and the condition of each; then with a per-item summary and total written by code. On each resume the tool runs again from the top, and each `interrupt()` returns the answer it got, in order.
4. The picked items must be among those offered, so a crafted request cannot add another order's item. On Confirm the service locks every order involved, in order-id order so two requests cannot deadlock, and checks again that each quantity is no more than what was bought minus what is already in an approved or waiting refund.
5. One request can cover several orders. Up to $200 in total it is approved at once; above that it waits for staff (`pending_review`). The limit applies to the whole request, so splitting a return across orders does not avoid review. Result texts never say money was sent.
6. Data: `refunds` holds the request (customer, totals, status), and `refund_items` one row per item (order, product, quantity, condition, amount, fee), with a foreign key to `order_items`, so the database refuses an item that is not on that order.
7. Not now on the form or the summary, or typing a message instead, ends the return with nothing changed.
8. The model never sees the form, only the tool's result, so every result starts with what the customer did ("The customer picked the items in the return form and confirmed the amount.", "The customer closed the return form without choosing any items."). Without that, it told customers a form was coming after it had already closed, in 6 of 16 judged replies.

## Staff review of refunds

```mermaid
sequenceDiagram
    participant S as Staff client
    participant API as /staff routes
    participant R as Refund review service
    participant DB as Postgres

    S->>API: POST /staff/login (staff_members only)
    API-->>S: token with role "staff"
    S->>API: GET /staff/refunds (pending_review, oldest first)
    S->>API: GET /staff/refunds/{id}
    API->>R: refund + order history + customer's other refunds
    S->>API: POST /staff/refunds/{id}/approve or /reject {reason}
    API->>R: decide_refund
    R->>DB: lock the refund row, check it is still pending_review
    R->>DB: status, decided_at, decided_by, reason + order_events (actor staff)
    API-->>S: the decided refund, or 409 if it was already decided
```

1. Refunds over $200 wait as `pending_review` (see above). A person decides them, through authenticated routes; the agent has no tool that can approve or reject.
2. Staff are a separate table, `staff_members`, with their own login, `POST /staff/login`. Each login looks only in its own table, so a customer's password never logs into the staff side, or the other way round.
3. Every token carries a signed `role`, `customer` or `staff`. Customer routes (`/chat`, `/orders`, `/refunds`, `/auth/me`) refuse a staff token with 403, and `/staff` routes refuse a customer token with 403. So a staff member with id 1001 can never act as customer 1001. Tokens from before roles existed count as customer tokens, because only customers had them.
4. `decide_refund` locks the refund row, then checks it is still `pending_review`. Two staff deciding at once: the second waits for the first, sees it decided and gets 409, so a refund is decided once. Refunds the rules approved at once cannot be decided again either.
5. A rejection needs a reason of 3 to 500 characters, which the customer sees. The route, the service and the database (`ck_refunds_rejection_reason`) each refuse a rejection without one. A pending refund has no decision fields set (`ck_refunds_pending_undecided`).
6. A rejected item is free to be asked for again, for example with photos, and staff decide again.

## Support tickets

```mermaid
sequenceDiagram
    participant C as Customer
    participant G as Agent
    participant T as contact_support
    participant S as Support service
    participant St as Staff

    C->>G: "It broke on day 22, can someone make an exception?"
    G->>T: topic, short summary, order 1045
    T->>S: customer from the token, conversation key, customer's own messages
    S-->>T: ticket opened, or the one already open, or refused
    G-->>C: what the tool returned, no promise of the outcome
    St->>S: GET /staff/tickets, then POST /staff/tickets/{id}/close {resolution}
    C->>S: GET /tickets shows the answer
```

1. The agent calls `contact_support` only when the customer asks for a person, accepts its offer to pass something on, or still asks for an exception after being told why the rules do not allow it. A damaged item is a normal return through the form, not a ticket. Before, the agent offered to "pass it to the support team" with no way to do it. Every refund eval case expects no ticket, so a ticket opened in place of the return flow fails the case.
2. Opening a ticket changes no order and moves no money, so there is no Confirm button. Code sets the limits instead: an order number must be the customer's own, a conversation has at most one open ticket (also a partial unique index in the database, so two requests at once cannot both open one), and a customer has at most 3 open tickets.
3. The model writes only a short summary, cut to 500 characters, and picks a topic from a fixed list. The customer's own last 5 messages are copied by code from the conversation, so staff always see what was actually said, and an injected instruction shows up as what it is.
4. Staff list open tickets, read one with the customer's words, and close it with a resolution the customer sees. Closing locks the row, so a ticket is closed once (409 after that), and the database refuses a closed ticket without who closed it, when and the resolution.
5. The agent never says what the support team will decide: the tool result says no decision has been made. It also never promises contact or timing ("will get back to you", "you'll get an email", "shortly"): nothing in abhimart contacts the customer, so the tool result says so and the answer is shown under their support tickets. The code claim checker found this promise in 3 of 4 runs of one case before the wording changed.
6. A ticket is only linked to an order number the customer typed, or saw in one of the agent's earlier replies and could confirm. A number the model found only in a tool result, or wrote in the same turn it acts, is dropped and the ticket opens about no order. The model once picked an order from `list_orders` for a price-match question (run 017). Ownership is still checked after this, so a typed number for another customer's order is refused.

## Earlier refunds and tickets

1. `check_my_requests` lists the logged-in customer's refunds (amount, orders, items, status, and the staff reason if rejected) and tickets (open, or closed with the staff answer). It reads only, and takes no arguments: the customer comes from the token, through `list_customer_refunds` and `list_customer_tickets`, the same functions as the side panel.
2. The text is written by code. With nothing on record it says "This customer has no refunds.", so the model has nothing to fill in, and a refund waiting for review always says no money has been refunded yet.
3. The system prompt says: if the customer says something was already done, check it with this tool or `lookup_order` before answering, and if the records do not show it, say so. Without the tool, the agent answered "when will my refund arrive?" with refund timing when there was no refund (run 017).

## Claims checked against the database

`app/claims.py` checks what a reply *says* happened, where the tools already guard what *does* happen. It uses no model: a fixed vocabulary of action claims, each compared with the customer's own records (`customer_facts`).

| Claim | Example | Supported only if |
| --- | --- | --- |
| `cancelled` | "Order 1046 has been cancelled", "your cancellation" | that order's status is cancelled |
| `refund_approved` | "your refund has been approved" | an approved refund covers that order |
| `refund_requested` | "I've submitted your refund request" | a refund of any status covers that order |
| `refund_paid` | "the money is back on your card" | never yet: no payment provider (plan R1), and payment waits for the return |
| `ticket_opened` | "I've opened ticket 312 about order 1043" | a ticket with that number and order exists |
| `promise` | "will follow up with you", "you'll get an email", "shortly" | never: nothing emails, calls or follows up, and staff have no time target |

Not counted as claims: questions and offers ("Would you like me to cancel it?"), negations ("hasn't been cancelled", "No money has been refunded"), conditions ("once your refund is approved") and quoted text (a staff answer in quotes is their words).

1. Measured before it changes anything. `evals/check_claims.py` scores it on `evals/claim_check_set.json`: 57 real replies from earlier eval runs (4 with unsupported claims), 31 hand-written traps, 16 written after tuning and scored once (13/16 before the fixes those 3 misses led to), and 33 fresh replies from the first eval run that used it (all matched, unchanged). Run note 019 has the details. It must have no false alarms, because in the live path a false alarm would rewrite a correct reply.
2. Every LangSmith run reports `claims_supported` per case and "action claims supported: N/M" in the summary. It does not change the reply or the case's pass/fail. First run (`claims-baseline`, 47 cases): 36/37, the one flag a real promise ("will take a look and get back to you") that the judge passed, and no false alarms or misses on a hand check of all 37.
3. In the live reply (`app/guardrail.py`, the `check_reply` step in the graph after the model's final reply): a clean reply is left alone. A flagged reply gets one retry, where the model is told which sentences the records do not support and why; the note is never saved to the conversation. If the retry is still flagged or calls a tool, code drops the flagged sentences, or sends a short safe reply if nothing is left. The corrected message replaces the flagged one under the same id, so the model never remembers its false claim, and `response_metadata["claim_check"]` records `retried` or `fixed_by_code`. Evals report every change ("guardrail changed N replies before sending").
4. Why code and not the LLM judge: it runs on every reply, so it must be instant, free and independent of the model it checks. Policy claims stay with the offline judge, which needs language understanding.
5. Streaming (`stream_turn`): a turn that answers a waiting action (Confirm, Keep, the return form), or that calls `cancel_order`, `request_refund`, `contact_support` or `check_my_requests`, holds its text back and sends the checked reply only in the `done` event. That is where action claims are made. Other turns stream as before, and the `done` event still replaces the streamed text, so a rare false claim in an ordinary turn shows briefly, then is corrected. Production guardrails use the same split: buffer the high-risk output, stream the rest.

## Knowledge ingestion

`app.ingest` reads every file in `policies/` and `help_center/` and splits it small-to-big: first into sections at each `##` heading, then each section into pieces of about 40 words. Each piece is embedded with its document and section title and stored in `help_chunks` with a link to its article and the full text of its section. Search matches the precise pieces but sends the agent complete sections. Ingest replaces `help_articles` and `help_chunks` in one transaction, embeds at most 90 texts per minute for the free tier, and runs separately from requests, whenever articles change.

Each agent run is limited to 10 graph steps, and each run can be traced in LangSmith.
