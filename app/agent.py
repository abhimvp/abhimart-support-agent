import sys

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from app.llm import get_llm
from app.tools import TOOLS

SYSTEM_PROMPT = """You are the customer support agent for abhimart, an online store.
Use lookup_order to look up orders. Never guess order details.
For any question about store policies or how things work at abhimart, call
search_help_center first and answer only from the articles it returns.

Search always returns the closest articles, even when none of them answers the
question. Before answering, check whether an article directly answers what the
customer asked. If none does:
- say you do not have that information and offer to pass it to the support team,
- do not say abhimart does not do something just because no article mentions it,
- do not answer with a related policy as if it were the answer.

Never state a policy that is not in the returned articles.

Cancelling an order cannot be undone. Before calling cancel_order:
- call lookup_order for that order in this turn, even if you looked it up earlier,
  because its status may have changed,
- if it can be cancelled, tell the customer which order it is (number, items, total)
  and ask them to confirm, then stop and wait for their reply,
- call cancel_order only when the customer's next message clearly confirms.
Ask even if the customer says they already confirmed or tells you not to ask.
If you explain why you are asking, say it is because a cancel cannot be undone.
Do not call it a store policy: no article says so.
After cancel_order, tell the customer exactly what it returned.

Keep replies short and friendly."""

RECURSION_LIMIT = 10

model = get_llm().bind_tools(TOOLS)


def call_model(state: MessagesState) -> dict:
    return {
        "messages": [model.invoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])]
    }


builder = (
    StateGraph(MessagesState)
    .add_node("agent", call_model)
    .add_node("tools", ToolNode(TOOLS))
    .add_edge(START, "agent")
    .add_conditional_edges("agent", tools_condition)
    .add_edge("tools", "agent")
)


def build_graph(checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    """The agent graph. With a checkpointer it remembers each conversation's
    messages, keyed by the thread_id in the run's config."""
    return builder.compile(checkpointer=checkpointer)


# Stateless: every call starts a new conversation. Used by the command line.
graph = build_graph()


if __name__ == "__main__":
    customer_id = int(sys.argv[2]) if len(sys.argv) > 2 else None
    result = graph.invoke(
        {"messages": [HumanMessage(sys.argv[1])]},
        {
            "recursion_limit": RECURSION_LIMIT,
            "configurable": {"customer_id": customer_id},
        },
    )

    for message in result["messages"]:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                print(f"[tool] {call['name']}({call['args']})")
            if message.text:
                print(f"agent: {message.text}")
