"""One chat turn: a customer message, or the customer's answer to a waiting action.

Kept apart from the route so the API, the evals and the tests run the same code.
"""

from uuid import UUID

from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent import RECURSION_LIMIT
from app.memory import thread_id_for
from app.schemas import ChatResponse, OrderRead, PendingAction


class NothingToConfirm(Exception):
    """The customer answered Confirm or Keep, but no action is waiting."""


def confirmation_question(order: OrderRead) -> str:
    """Written by code, not the model, so the customer always sees the real order."""
    items = ", ".join(f"{item.quantity} x {item.product.name}" for item in order.items)
    return (
        f"Cancel order {order.id} ({items}, total ${order.total})? "
        "This cannot be undone. Choose Confirm to cancel it or Keep to keep it."
    )


def run_turn(
    graph: CompiledStateGraph,
    customer_id: int,
    conversation_id: UUID,
    message: str | None = None,
    confirm: bool | None = None,
) -> ChatResponse:
    config = {
        "recursion_limit": RECURSION_LIMIT,
        "configurable": {
            "customer_id": customer_id,
            "thread_id": thread_id_for(customer_id, conversation_id),
        },
    }
    waiting = bool(graph.get_state(config).interrupts)

    if confirm is not None:
        if not waiting:
            raise NothingToConfirm
        result = graph.invoke(Command(resume=confirm), config)
    else:
        if waiting:
            # The customer typed instead of answering, so the waiting cancel is
            # dropped (the order is kept) before their message is handled. The
            # paused tool call must get a result before the model sees new text.
            graph.invoke(Command(resume=False), config)
        result = graph.invoke({"messages": [HumanMessage(message)]}, config)

    if result.get("__interrupt__"):
        value = result["__interrupt__"][0].value
        order = OrderRead.model_validate(value["order"])
        return ChatResponse(
            reply=confirmation_question(order),
            conversation_id=conversation_id,
            pending_action=PendingAction(action=value["action"], order=order),
        )
    return ChatResponse(reply=result["messages"][-1].text, conversation_id=conversation_id)
