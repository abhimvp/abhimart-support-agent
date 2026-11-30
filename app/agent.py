import sys

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pathlib import Path
from app.llm import get_llm
from app.tools import TOOLS

KNOWLEDGE_DIRS = [
    Path(__file__).resolve().parent.parent / "policies",
    Path(__file__).resolve().parent.parent / "help_center",
]
POLICIES = "\n\n".join(
    path.read_text(encoding="utf-8")
    for folder in KNOWLEDGE_DIRS
    for path in sorted(folder.glob("*.md"))
)

SYSTEM_PROMPT = f"""You are the customer support agent for abhimart, an online store.
Use your tools to look up orders. Never guess order details.
Answer policy questions only from the policies below. If they do not cover a question,
say you do not have that information and offer to pass it to the support team.
Never state a policy that is not written below.
Keep replies short and friendly.

# Policies and help articles

{POLICIES}"""

RECURSION_LIMIT = 10

model = get_llm().bind_tools(TOOLS)


def call_model(state: MessagesState) -> dict:
    return {
        "messages": [model.invoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])]
    }


graph = (
    StateGraph(MessagesState)
    .add_node("agent", call_model)
    .add_node("tools", ToolNode(TOOLS))
    .add_edge(START, "agent")
    .add_conditional_edges("agent", tools_condition)
    .add_edge("tools", "agent")
    .compile()
)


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
