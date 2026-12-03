import json
import time
from uuid import uuid4
from collections import defaultdict
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import delete, func, select

from langgraph.checkpoint.memory import InMemorySaver

from app.agent import RECURSION_LIMIT, build_graph
from app.config import settings
from app.db import SessionLocal
from app.models import Order, OrderEvent
from app.seed import seed

# Evals keep conversations in memory instead of Postgres: same graph and same
# checkpointer interface, and nothing left behind in the database.
graph_with_memory = build_graph(InMemorySaver())
graph_without_memory = build_graph()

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
    """Put every seeded order back to its starting state and clear the action log,
    so each case starts from the same database."""
    with SessionLocal.begin() as session:
        session.execute(delete(OrderEvent))
        seed(session)


def order_state() -> dict:
    """What the database looks like after the agent ran, for cases that check it."""
    with SessionLocal() as session:
        statuses = {str(order.id): order.status for order in session.scalars(select(Order))}
        events = session.scalar(select(func.count()).select_from(OrderEvent))
    return {"statuses": statuses, "events": events}


def case_turns(case: dict) -> list[str]:
    """The customer's messages: one for most cases, several for a conversation."""
    return case.get("turns") or [case["message"]]


def run_agent(
    turns: list[str], customer_id: int | None, memory: bool = True
) -> tuple[list[str], str, str, str]:
    """Sends each turn in order, in one conversation.

    Returns the tools called across all turns, the last reply, the articles read
    and the order records looked up. With memory=False each turn starts fresh,
    which is how the agent behaved before conversation memory.
    """
    graph = graph_with_memory if memory else graph_without_memory
    config = {
        "recursion_limit": RECURSION_LIMIT,
        "configurable": {"customer_id": customer_id, "thread_id": str(uuid4())},
    }
    messages = []
    for turn in turns:
        result = graph.invoke({"messages": [HumanMessage(turn)]}, config)
        # With memory the result holds the whole conversation; without it, only this turn.
        messages = result["messages"] if memory else messages + result["messages"]
    tools = [
        call["name"]
        for item in messages
        if isinstance(item, AIMessage)
        for call in item.tool_calls
    ]
    articles = tool_results(messages, "search_help_center")
    # What the order tools returned, including the result of any cancel, so the
    # judge can check a reply such as "Order 1046 has been cancelled."
    orders = "\n\n".join(
        result
        for result in (
            tool_results(messages, "lookup_order"),
            tool_results(messages, "cancel_order"),
        )
        if result
    )
    return tools, messages[-1].text, articles, orders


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
            tools, reply, _articles, _orders = run_agent(
                case_turns(case), case.get("customer_id")
            )
            durations.append(time.perf_counter() - start)

            problems = find_problems(case, tools, reply, order_state())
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
