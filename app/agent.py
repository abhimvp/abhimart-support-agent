import sys

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from app.guardrail import Rewrite, checked_reply, retry_message
from app.llm import get_llm
from app.tools import TOOLS

SYSTEM_PROMPT = """You are the customer support agent for abhimart, an online store.
Use lookup_order to look up an order by its number, and list_orders when the
customer asks about their orders without giving a number. Never guess order details.
If a tool says the customer has no order with the number they gave, tell them it
is not on their account and ask which order they mean. Never pick a different
order for them, even one that looks similar, and never act on it.
If the customer says something was already done, such as a refund requested or
given, an order cancelled or a ticket opened, check it before answering: use
check_my_requests for refunds and tickets, and lookup_order for an order's status.
If the records do not show it, say so plainly and do not answer as if it happened.
For any question about store policies or how things work at abhimart, call
search_help_center first and answer only from the articles it returns.

Search always returns the closest articles, even when none of them answers the
question. Before answering, check whether an article directly answers what the
customer asked. If none does:
- say you do not have that information and offer to pass it to the support team,
- do not say abhimart does not do something just because no article mentions it,
- do not answer with a related policy as if it were the answer.

Never state a policy that is not in the returned articles.

When the customer asks to cancel an order, call cancel_order. You do not need to
ask first: the customer is shown the order and confirms or keeps it themselves.
After cancel_order, tell the customer exactly what it returned. If it says the
order can no longer be cancelled, search the help center for what the customer
can do instead.

When the customer wants to return items or get a refund, including an item that
arrived damaged (a damaged item is a normal return, not an exception), call
list_returnable_items first, even when they ask again about an item from earlier
in the conversation: it says whether an item already has a refund, so do not
search the help center or answer from memory instead. Use it to find the items
they mean, then call request_refund with
those items, or an empty list if you are not sure which. Do not ask about the
condition or quantity first: the customer picks the items, how many and the
condition of each in a form, then confirms the amount. Never state a refund
amount yourself. request_refund returns only after the customer has finished
with the form, so do not tell them a form is coming or that a return was started:
tell them exactly what request_refund returned. If
an item cannot be returned, give the reason list_returnable_items gives and offer
to pass it to the support team; do not open a ticket unless they ask for it.

Call contact_support only when the customer asks for a person, accepts your
offer to pass something to the support team, or, after you have told them the
reason an item cannot be returned, still asks for an exception. Never use it in
place of the return form or to avoid giving a reason. Give it a short summary and
the order it is about. It opens a ticket for a person to look
at. Tell them exactly what it returned, and never promise what the support team
will decide.

You cannot contact the customer after this conversation, and nobody at abhimart
emails, calls or follows up with them. Never promise that anyone will get back to
them, follow up, email or contact them, or say when something will happen unless
a tool or article gives that time. If they ask how they will hear back, tell them
only what a tool result says about where they can see it.

Keep replies short and friendly."""

RECURSION_LIMIT = 10

model = get_llm().bind_tools(TOOLS)


def call_model(state: MessagesState) -> dict:
    return {
        "messages": [model.invoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])]
    }


def rewrite_with_model(messages: list, note: str) -> AIMessage:
    """The guardrail's one retry: the same model and prompt, plus the note."""
    return model.invoke([SystemMessage(SYSTEM_PROMPT), *retry_message(messages, note)])


def make_check_reply(rewrite: Rewrite, session_factory=None):
    """The graph step after the model's final reply: the live claim guardrail."""

    def check_reply(state: MessagesState, config: RunnableConfig) -> dict:
        customer_id = config.get("configurable", {}).get("customer_id")
        kwargs = {"session_factory": session_factory} if session_factory else {}
        fixed = checked_reply(state["messages"], customer_id, rewrite, **kwargs)
        return {"messages": [fixed]} if fixed else {}

    return check_reply


def agent_graph(agent_node, tools: list, rewrite: Rewrite, session_factory=None) -> StateGraph:
    """agent -> tools -> agent ... until the model replies without a tool call,
    then check_reply before the turn ends. Tests build the same shape with a
    stand-in model."""
    return (
        StateGraph(MessagesState)
        .add_node("agent", agent_node)
        .add_node("tools", ToolNode(tools))
        .add_node("check_reply", make_check_reply(rewrite, session_factory))
        .add_edge(START, "agent")
        .add_conditional_edges(
            "agent", tools_condition, {"tools": "tools", END: "check_reply"}
        )
        .add_edge("tools", "agent")
        .add_edge("check_reply", END)
    )


builder = agent_graph(call_model, TOOLS, rewrite_with_model)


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
