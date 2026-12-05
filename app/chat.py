"""One chat turn: a customer message, or the customer's answer to a waiting action.

Kept apart from the route so the API, the evals and the tests run the same code.
"""

from collections.abc import Iterator
from uuid import UUID

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent import RECURSION_LIMIT
from app.config import settings
from app.memory import thread_id_for
from app.schemas import ChatResponse, PendingAction


class NothingToConfirm(Exception):
    """The customer answered Confirm or Keep, but no action is waiting."""


def confirmation_question(pending: PendingAction) -> str:
    """Written by code, not the model, so the customer always sees the real order
    and the real amount."""
    order = pending.order
    items = ", ".join(f"{item.quantity} x {item.product.name}" for item in order.items)
    if pending.action == "request_refund" and pending.refund is not None:
        refund = pending.refund
        fee = (
            f", after a ${refund.restocking_fee} restocking fee"
            if refund.restocking_fee > 0
            else ""
        )
        review = (
            f" Refunds over ${settings.refund_review_threshold} are approved by our"
            " support team after you confirm."
            if refund.needs_review
            else ""
        )
        return (
            f"Request a refund of ${refund.amount} for order {order.id} "
            f"({items}, {refund.condition}{fee})?{review} "
            "Choose Confirm to request it or Not now to leave it."
        )
    return (
        f"Cancel order {order.id} ({items}, total ${order.total})? "
        "This cannot be undone. Choose Confirm to cancel it or Keep to keep it."
    )


def turn_config(customer_id: int, conversation_id: UUID) -> dict:
    return {
        "recursion_limit": RECURSION_LIMIT,
        "configurable": {
            "customer_id": customer_id,
            "thread_id": thread_id_for(customer_id, conversation_id),
        },
    }


def start_turn(
    graph: CompiledStateGraph,
    config: dict,
    message: str | None,
    confirm: bool | None,
) -> Command | dict:
    """What to send the graph for this turn. Refuses an answer with nothing waiting."""
    waiting = bool(graph.get_state(config).interrupts)
    if confirm is not None:
        if not waiting:
            raise NothingToConfirm
        return Command(resume=confirm)
    if waiting:
        # The customer typed instead of answering, so the waiting cancel is
        # dropped (the order is kept) before their message is handled. The
        # paused tool call must get a result before the model sees new text.
        graph.invoke(Command(resume=False), config)
    return {"messages": [HumanMessage(message)]}


def finish_turn(
    graph: CompiledStateGraph, config: dict, conversation_id: UUID
) -> ChatResponse:
    """The reply, read from the saved state: the code-written question if a cancel
    is waiting, otherwise the model's last message."""
    state = graph.get_state(config)
    if state.interrupts:
        pending = PendingAction.model_validate(state.interrupts[0].value)
        return ChatResponse(
            reply=confirmation_question(pending),
            conversation_id=conversation_id,
            pending_action=pending,
        )
    return ChatResponse(
        reply=state.values["messages"][-1].text, conversation_id=conversation_id
    )


def run_turn(
    graph: CompiledStateGraph,
    customer_id: int,
    conversation_id: UUID,
    message: str | None = None,
    confirm: bool | None = None,
) -> ChatResponse:
    config = turn_config(customer_id, conversation_id)
    graph.invoke(start_turn(graph, config, message, confirm), config)
    return finish_turn(graph, config, conversation_id)


def stream_turn(
    graph: CompiledStateGraph,
    customer_id: int,
    conversation_id: UUID,
    message: str | None = None,
    confirm: bool | None = None,
) -> Iterator[str | ChatResponse]:
    """Like run_turn, but yields the model's text as it is written, then the final
    ChatResponse. Only the agent node's text is sent, never tool calls or results."""
    config = turn_config(customer_id, conversation_id)
    graph_input = start_turn(graph, config, message, confirm)
    for chunk, metadata in graph.stream(graph_input, config, stream_mode="messages"):
        if (
            metadata["langgraph_node"] == "agent"
            and isinstance(chunk, AIMessage)
            and chunk.text
        ):
            yield chunk.text
    yield finish_turn(graph, config, conversation_id)
