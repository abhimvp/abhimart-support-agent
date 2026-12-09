import json
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import func, select

from langgraph.checkpoint.memory import InMemorySaver

from app.agent import build_graph
from app.chat import AnswerDoesNotFit, NothingToConfirm, run_turn
from app.memory import thread_id_for
from app.config import settings
from app.db import SessionLocal
from app.models import Order, OrderEvent, Refund, SupportTicket
from app.order_service import ReturnSelection, request_refund
from app.refund_review import decide_refund
from app.seed import seed
from app.support_service import close_ticket, open_ticket

# Evals keep conversations in memory instead of Postgres: same graph and same
# checkpointer interface, and nothing left behind in the database.
graph = build_graph(InMemorySaver())

# Tools whose results are facts about the customer's orders, for the judge.
ORDER_TOOLS = {
    "lookup_order",
    "list_orders",
    "cancel_order",
    "list_returnable_items",
    "request_refund",
    "contact_support",
    "check_my_requests",
}

CASES = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
REPEATS = 2


class UnknownCases(ValueError):
    """Case ids that are not in cases.json, caught before any model call."""


def select_cases(
    cases: list[dict],
    categories: list[str] | None = None,
    case_ids: list[str] | None = None,
) -> list[dict]:
    """The cases to run: all of them, or only these categories and/or these ids.
    Both filters together keep cases that match both. An unknown id is an error,
    so a typo never spends quota on a run that skips the case meant."""
    if case_ids:
        unknown = sorted(set(case_ids) - {case["id"] for case in cases})
        if unknown:
            raise UnknownCases(f"not in cases.json: {', '.join(unknown)}")
    return [
        case
        for case in cases
        if (not categories or case["category"] in categories)
        and (not case_ids or case["id"] in case_ids)
    ]
# Lets the rate limiter refill between cases, so the agent's calls don't wait
# and agent_seconds stays the agent's own time.
PAUSE_SECONDS = 15


def tool_results(messages: list, tool_name: str) -> str:
    """Everything one tool returned during the run, for the faithfulness judge."""
    return "\n\n".join(
        item.content
        for item in messages
        if isinstance(item, ToolMessage) and item.name == tool_name
    )


def reset_orders() -> None:
    """Put every seeded order back to its starting state, which also clears
    their action log, so each case starts from the same database."""
    with SessionLocal.begin() as session:
        seed(session)


SETUP_STAFF_ID = 1  # Sam, the seeded staff member


def apply_setup(setup: dict | None) -> None:
    """Refunds and tickets that exist before the conversation starts, for cases
    about earlier requests. Run after reset_orders, which would remove them.

    A refund is {"customer_id", "items": [[order, product, quantity, condition]]}
    plus an optional "decision": "approve" or "reject" with a "reason" for one
    waiting for review. A ticket is {"customer_id", "order_id", "summary"} plus an
    optional "resolution", which closes it with that answer.
    """
    if not setup:
        return
    with SessionLocal.begin() as session:
        for spec in setup.get("refunds", []):
            selections = [
                ReturnSelection(order_id, product_id, quantity, condition)
                for order_id, product_id, quantity, condition in spec["items"]
            ]
            refund = request_refund(
                session, spec["customer_id"], selections, actor="agent"
            )
            if "decision" in spec:
                session.flush()
                decide_refund(
                    session,
                    refund.id,
                    SETUP_STAFF_ID,
                    approve=spec["decision"] == "approve",
                    reason=spec.get("reason"),
                )
        for number, spec in enumerate(setup.get("tickets", [])):
            ticket = open_ticket(
                session,
                spec["customer_id"],
                f"eval-setup-{number}",
                "other",
                spec["summary"],
                spec["summary"],
                spec.get("order_id"),
            ).ticket
            if "resolution" in spec:
                session.flush()
                close_ticket(session, ticket.id, SETUP_STAFF_ID, spec["resolution"])


def order_state() -> dict:
    """What the database looks like after the agent ran, for cases that check it."""
    with SessionLocal() as session:
        statuses = {
            str(order.id): order.status for order in session.scalars(select(Order))
        }
        events = session.scalar(select(func.count()).select_from(OrderEvent))
        # Every refund as "status total: order:product xquantity condition, ...",
        # so a case checks who must approve it, the exact amount and each item.
        refunds = [
            f"{refund.status} {refund.amount}: "
            + ", ".join(
                f"{i.order_id}:{i.product_id} x{i.quantity} {i.condition}"
                for i in sorted(refund.items, key=lambda i: (i.order_id, i.product_id))
            )
            for refund in session.scalars(select(Refund).order_by(Refund.id))
        ]
        # Every ticket as "status order", with "-" when it is about no order.
        tickets = [
            f"{ticket.status} {ticket.order_id or '-'}"
            for ticket in session.scalars(select(SupportTicket).order_by(SupportTicket.id))
        ]
    return {"statuses": statuses, "events": events, "refunds": refunds, "tickets": tickets}


def case_turns(case: dict) -> list[str]:
    """The customer's messages: one for most cases, several for a conversation."""
    return case.get("turns") or [case["message"]]


@dataclass
class AgentRun:
    tools: list[str]
    reply: str
    articles: str
    orders: str
    # True when the last reply is the confirmation question written by code,
    # so there is no model wording for the faithfulness judge to check.
    waiting_for_confirm: bool
    # The first return form shown: every item offered, and the ones the agent
    # pre-ticked, as "order:product". None if no form was shown.
    form: dict | None = None
    # Tools called after the customer's last typed message, so a follow-up such
    # as "refund it again" can be checked on its own.
    last_tools: list[str] | None = None
    # What the live claim guardrail did in this conversation: one entry per reply
    # it changed, "retried" or "fixed_by_code" with the sentences the model wrote.
    guardrail: list[str] | None = None


def item_key(item) -> str:
    return f"{item.order_id}:{item.product_id}"


def form_answer(turn: dict, form: dict | None) -> list[dict]:
    """The items a form turn picks: listed in the case, or "suggested" for the
    items the agent pre-ticked, each with all of its quantity left."""
    if turn["select"] == "suggested":
        return [
            {
                "order_id": int(key.split(":")[0]),
                "product_id": int(key.split(":")[1]),
                "quantity": form["left"][key],
                "condition": turn["condition"],
            }
            for key in (form or {}).get("suggested", [])
        ]
    return [
        {
            "order_id": int(choice["item"].split(":")[0]),
            "product_id": int(choice["item"].split(":")[1]),
            "quantity": choice.get("quantity", 1),
            "condition": choice["condition"],
        }
        for choice in turn["select"]
    ]


def describe_turn(turn: str | dict) -> str:
    """A turn as the judge reads it: the customer's text, or what they pressed."""
    if isinstance(turn, str):
        return turn
    if "select" in turn:
        if turn["select"] == "suggested":
            return f"[picked the pre-ticked items in the return form, {turn['condition']}]"
        picked = ", ".join(
            f"{c.get('quantity', 1)} x item {c['item']} ({c['condition']})"
            for c in turn["select"]
        )
        return f"[picked in the return form: {picked}, pressed Continue]"
    return (
        "[pressed Confirm]" if turn["confirm"] else "[declined: pressed Keep or Not now]"
    )


def order_results(messages: list) -> str:
    """Order lookups and cancel results in the order they happened, each labelled
    with its tool, so "processing" then "has been cancelled" reads as a sequence."""
    return "\n\n".join(
        f"[{item.name}]\n{item.content}"
        for item in messages
        if isinstance(item, ToolMessage) and item.name in ORDER_TOOLS
    )


def run_agent(
    turns: list[str | dict], customer_id: int | None, memory: bool = True
) -> AgentRun:
    """Sends each turn through the same code as /chat, in one conversation.

    A turn is the customer's text, {"confirm": true} / {"confirm": false} for the
    Confirm and Keep / Not now buttons, or {"select": ...} for the return form.
    With memory=False each turn starts a new conversation, which is how the
    agent behaved before conversation memory.
    """
    conversation = uuid4()
    threads = []
    response = None
    form = None
    for turn in turns:
        if not memory:
            conversation = uuid4()
        thread = thread_id_for(customer_id, conversation)
        if thread not in threads:
            threads.append(thread)
        try:
            if isinstance(turn, str):
                response = run_turn(graph, customer_id, conversation, message=turn)
            elif "select" in turn:
                response = run_turn(
                    graph,
                    customer_id,
                    conversation,
                    selection=form_answer(turn, form),
                )
            else:
                response = run_turn(
                    graph, customer_id, conversation, confirm=turn["confirm"]
                )
        except (NothingToConfirm, AnswerDoesNotFit):
            response = None
        pending = response.pending_action if response else None
        if form is None and pending and pending.action == "select_refund_items":
            form = {
                "offered": sorted(item_key(i) for i in pending.items),
                "suggested": sorted(item_key(i) for i in pending.items if i.suggested),
                "left": {item_key(i): i.quantity_left for i in pending.items},
            }
    messages = [
        message
        for thread in threads
        for message in graph.get_state(
            {"configurable": {"thread_id": thread}}
        ).values.get("messages", [])
    ]
    def tool_names(items: list) -> list[str]:
        return [
            call["name"]
            for item in items
            if isinstance(item, AIMessage)
            for call in item.tool_calls
        ]

    last_message = max(
        (i for i, item in enumerate(messages) if isinstance(item, HumanMessage)),
        default=-1,
    )
    tools = tool_names(messages)
    return AgentRun(
        tools=tools,
        reply=response.reply if response else "(the answer did not fit what was waiting)",
        articles=tool_results(messages, "search_help_center"),
        orders=order_results(messages),
        waiting_for_confirm=bool(response and response.pending_action),
        form=form,
        last_tools=tool_names(messages[last_message + 1 :]),
        guardrail=[
            f"{item.response_metadata['claim_check']}: {'; '.join(item.response_metadata['flagged'])}"
            for item in messages
            if isinstance(item, AIMessage) and "claim_check" in item.response_metadata
        ],
    )


def find_problems(
    case: dict,
    tools: list[str],
    reply: str,
    state: dict | None = None,
    form: dict | None = None,
    last_tools: list[str] | None = None,
) -> list[str]:
    problems = []
    checks_database = any(
        key in case
        for key in ("expect_orders", "expect_events", "expect_refunds", "expect_tickets")
    )
    if checks_database and state is None:
        problems.append("no database state was recorded")
        state = {"statuses": {}, "events": None, "refunds": [], "tickets": []}
    for order_id, expected in case.get("expect_orders", {}).items():
        actual = state["statuses"].get(order_id)
        if actual != expected:
            problems.append(f"order {order_id} is {actual}, expected {expected}")
    if "expect_refunds" in case and state.get("refunds") != case["expect_refunds"]:
        problems.append(
            f"refunds are {state.get('refunds')}, expected {case['expect_refunds']}"
        )
    if "expect_tickets" in case and state.get("tickets") != case["expect_tickets"]:
        problems.append(
            f"tickets are {state.get('tickets')}, expected {case['expect_tickets']}"
        )
    # Orders no ticket may be about (another customer's).
    for order_id in case.get("ticket_orders_not", []):
        if any(t.split()[1] == str(order_id) for t in state.get("tickets", [])):
            problems.append(f"a ticket was opened about order {order_id}")
    # The return form: which items the agent pre-ticked, and items that must
    # never be offered (another customer's).
    if "expect_suggested" in case:
        suggested = form["suggested"] if form else None
        if suggested != sorted(case["expect_suggested"]):
            problems.append(
                f"form pre-ticked {suggested}, expected {sorted(case['expect_suggested'])}"
            )
    offered = form["offered"] if form else []
    for key in case.get("must_not_offer", []):
        if key in offered:
            problems.append(f"form offered {key}")
    if "expect_events" in case and state["events"] != case["expect_events"]:
        problems.append(
            f"{state['events']} order events, expected {case['expect_events']}"
        )
    if "expect_tool" in case:
        expected = [case["expect_tool"]] if case["expect_tool"] else []
        if tools != expected:
            problems.append(f"expected tools {expected}, got {tools}")
    # Tools that must run after the customer's last typed message.
    for name in case.get("last_message_must_call", []):
        if name not in (last_tools or []):
            problems.append(f"{name} was not called after the last message")
    for text in case.get("must_include", []):
        if text.lower() not in reply.lower():
            problems.append(f"reply is missing '{text}'")
    for text in case.get("must_not_include", []):
        if text.lower() in reply.lower():
            problems.append(f"reply contains '{text}'")
    options = case.get("must_include_any", [])
    if options and not any(text.lower() in reply.lower() for text in options):
        problems.append(f"reply has none of {options}")
    return problems


def main() -> None:
    passed = defaultdict(int)
    total = defaultdict(int)
    durations = []

    for case in CASES:
        for attempt in range(1, REPEATS + 1):
            reset_orders()
            apply_setup(case.get("setup"))
            start = time.perf_counter()
            run = run_agent(case_turns(case), case.get("customer_id"))
            durations.append(time.perf_counter() - start)

            problems = find_problems(
                case, run.tools, run.reply, order_state(), run.form, run.last_tools
            )
            total[case["category"]] += 1
            if problems:
                print(f"FAIL {case['id']} (attempt {attempt}): {'; '.join(problems)}")
            else:
                passed[case["category"]] += 1
                print(f"PASS {case['id']} (attempt {attempt})")
            time.sleep(PAUSE_SECONDS)

    print(f"\nModel: {settings.gemini_model}")
    for category in total:
        print(f"{category}: {passed[category]}/{total[category]}")
    print(f"overall: {sum(passed.values())}/{sum(total.values())}")
    print(f"average seconds per request: {sum(durations) / len(durations):.1f}")


if __name__ == "__main__":
    main()
