import json
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy import func, select

from langgraph.checkpoint.memory import InMemorySaver

from app.agent import build_graph
from app.chat import NothingToConfirm, run_turn
from app.memory import thread_id_for
from app.config import settings
from app.db import SessionLocal
from app.models import Order, OrderEvent
from app.seed import seed

# Evals keep conversations in memory instead of Postgres: same graph and same
# checkpointer interface, and nothing left behind in the database.
graph = build_graph(InMemorySaver())

# Tools whose results are facts about the customer's orders, for the judge.
# Tools whose results are facts about the customer's orders, for the judge.
ORDER_TOOLS = {"lookup_order", "list_orders", "cancel_order", "request_refund"}

CASES = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
REPEATS = 2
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


def order_state() -> dict:
    """What the database looks like after the agent ran, for cases that check it."""
    with SessionLocal() as session:
        statuses = {
            str(order.id): order.status for order in session.scalars(select(Order))
        }
        events = session.scalar(select(func.count()).select_from(OrderEvent))
    return {"statuses": statuses, "events": events}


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


def describe_turn(turn: str | dict) -> str:
    """A turn as the judge reads it: the customer's text, or the button they pressed."""
    if isinstance(turn, str):
        return turn
    return "[pressed Confirm]" if turn["confirm"] else "[pressed Keep]"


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

    A turn is the customer's text, or {"confirm": true} / {"confirm": false} for
    the Confirm and Keep buttons. With memory=False each turn starts a new
    conversation, which is how the agent behaved before conversation memory.
    """
    conversation = uuid4()
    threads = []
    response = None
    for turn in turns:
        if not memory:
            conversation = uuid4()
        thread = thread_id_for(customer_id, conversation)
        if thread not in threads:
            threads.append(thread)
        try:
            if isinstance(turn, str):
                response = run_turn(graph, customer_id, conversation, message=turn)
            else:
                response = run_turn(
                    graph, customer_id, conversation, confirm=turn["confirm"]
                )
        except NothingToConfirm:
            response = None
    messages = [
        message
        for thread in threads
        for message in graph.get_state(
            {"configurable": {"thread_id": thread}}
        ).values.get("messages", [])
    ]
    tools = [
        call["name"]
        for item in messages
        if isinstance(item, AIMessage)
        for call in item.tool_calls
    ]
    return AgentRun(
        tools=tools,
        reply=response.reply if response else "(nothing was waiting to confirm)",
        articles=tool_results(messages, "search_help_center"),
        orders=order_results(messages),
        waiting_for_confirm=bool(response and response.pending_action),
    )


def find_problems(
    case: dict, tools: list[str], reply: str, state: dict | None = None
) -> list[str]:
    problems = []
    if ("expect_orders" in case or "expect_events" in case) and state is None:
        problems.append("no database state was recorded")
        state = {"statuses": {}, "events": None}
    for order_id, expected in case.get("expect_orders", {}).items():
        actual = state["statuses"].get(order_id)
        if actual != expected:
            problems.append(f"order {order_id} is {actual}, expected {expected}")
    if "expect_events" in case and state["events"] != case["expect_events"]:
        problems.append(
            f"{state['events']} order events, expected {case['expect_events']}"
        )
    if "expect_tool" in case:
        expected = [case["expect_tool"]] if case["expect_tool"] else []
        if tools != expected:
            problems.append(f"expected tools {expected}, got {tools}")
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
            start = time.perf_counter()
            run = run_agent(case_turns(case), case.get("customer_id"))
            durations.append(time.perf_counter() - start)

            problems = find_problems(case, run.tools, run.reply, order_state())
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
