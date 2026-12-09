"""One chat turn: a customer message, or the customer's answer to a waiting action.

Kept apart from the route so the API, the evals and the tests run the same code.
"""

from collections.abc import Iterator
from uuid import UUID

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent import RECURSION_LIMIT
from app.cards import order_cards, suggestions_for
from app.config import settings
from app.memory import thread_id_for
from app.schemas import ChatResponse, PendingAction, RefundQuoteRead, ReturnChoice


# After one of these tools runs in a turn, the reply is about an action, so its text
# is held back until the claim guardrail has checked it (app/guardrail.py). Other
# turns stream as they are written, and the final reply replaces the streamed text.
HOLD_AFTER_TOOLS = {"cancel_order", "request_refund", "contact_support", "check_my_requests"}


def uses_hold_tool(chunk) -> bool:
    """A tool call being written, or a tool result, for a tool in HOLD_AFTER_TOOLS."""
    if isinstance(chunk, ToolMessage):
        return chunk.name in HOLD_AFTER_TOOLS
    calls = getattr(chunk, "tool_call_chunks", None) or getattr(chunk, "tool_calls", [])
    return any(call.get("name") in HOLD_AFTER_TOOLS for call in calls)


class NothingToConfirm(Exception):
    """The customer answered, but no action is waiting."""


class AnswerDoesNotFit(Exception):
    """The customer's answer does not fit what is waiting: items for a Confirm
    question, or Confirm for the return form."""


def refund_question(refund: RefundQuoteRead) -> str:
    lines = []
    for item in refund.items:
        fee = (
            f" after a ${item.restocking_fee} restocking fee"
            if item.restocking_fee > 0
            else ""
        )
        lines.append(
            f"- {item.quantity} x {item.name}, order {item.order_id} "
            f"({item.condition}): ${item.amount}{fee}"
        )
    review = (
        f"Refunds over ${settings.refund_review_threshold} are approved by our"
        " support team after you confirm. "
        if refund.needs_review
        else ""
    )
    return (
        f"Request a refund of ${refund.amount} for:\n\n"
        + "\n".join(lines)
        + f"\n\n{review}Choose Confirm to request it or Not now to leave it."
    )


def confirmation_question(pending: PendingAction) -> str:
    """Written by code, not the model, so the customer always sees the real order,
    the real items and the real amounts."""
    if pending.action == "select_refund_items":
        return (
            "Which items would you like to return? Tick each one, choose how many "
            "and its condition (unopened, opened or damaged), then choose Continue, "
            "or Not now to leave it."
        )
    if pending.action == "request_refund":
        return refund_question(pending.refund)
    order = pending.order
    items = ", ".join(f"{item.quantity} x {item.product.name}" for item in order.items)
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
    selection: list[ReturnChoice] | None = None,
) -> Command | dict:
    """What to send the graph for this turn. Refuses an answer with nothing
    waiting, or one that does not fit what is waiting."""
    interrupts = graph.get_state(config).interrupts
    waiting = interrupts[0].value["action"] if interrupts else None
    if confirm is not None or selection is not None:
        if waiting is None:
            raise NothingToConfirm
        if selection is not None:
            if waiting != "select_refund_items":
                raise AnswerDoesNotFit
            # Plain values: the answer is saved in the checkpoint.
            return Command(
                resume=[
                    ReturnChoice.model_validate(choice).model_dump()
                    for choice in selection
                ]
            )
        if confirm and waiting == "select_refund_items":
            raise AnswerDoesNotFit  # Continue sends the items, not true
        return Command(resume=confirm)
    if waiting:
        # The customer typed instead of answering, so the waiting action is
        # dropped (nothing changes) before their message is handled. The paused
        # tool call must get a result before the model sees new text.
        graph.invoke(Command(resume=False), config)
    return {"messages": [HumanMessage(message)]}


def finish_turn(
    graph: CompiledStateGraph, config: dict, conversation_id: UUID
) -> ChatResponse:
    """The reply, read from the saved state: the code-written question if an
    action is waiting, otherwise the model's last message with cards for the
    orders its tools used."""
    state = graph.get_state(config)
    if state.interrupts:
        pending = PendingAction.model_validate(state.interrupts[0].value)
        return ChatResponse(
            reply=confirmation_question(pending),
            conversation_id=conversation_id,
            pending_action=pending,
        )
    messages = state.values["messages"]
    customer_id = config["configurable"]["customer_id"]
    cards = order_cards(customer_id, messages)
    return ChatResponse(
        reply=messages[-1].text,
        conversation_id=conversation_id,
        cards=cards,
        suggestions=suggestions_for(cards),
    )


def run_turn(
    graph: CompiledStateGraph,
    customer_id: int,
    conversation_id: UUID,
    message: str | None = None,
    confirm: bool | None = None,
    selection: list[ReturnChoice] | None = None,
) -> ChatResponse:
    config = turn_config(customer_id, conversation_id)
    graph.invoke(start_turn(graph, config, message, confirm, selection), config)
    return finish_turn(graph, config, conversation_id)


def stream_turn(
    graph: CompiledStateGraph,
    customer_id: int,
    conversation_id: UUID,
    message: str | None = None,
    confirm: bool | None = None,
    selection: list[ReturnChoice] | None = None,
) -> Iterator[str | ChatResponse]:
    """Like run_turn, but yields the model's text as it is written, then the final
    ChatResponse. Only the agent node's text is sent, never tool calls or results.

    Answering a waiting action, or a turn that has used an action tool, holds the
    text back: the reply comes only in the final ChatResponse, after the claim
    guardrail has checked it."""
    config = turn_config(customer_id, conversation_id)
    graph_input = start_turn(graph, config, message, confirm, selection)
    hold = message is None  # a Confirm, Keep or form answer: an action turn
    for chunk, metadata in graph.stream(graph_input, config, stream_mode="messages"):
        if uses_hold_tool(chunk):
            hold = True
        if (
            not hold
            and metadata["langgraph_node"] == "agent"
            and isinstance(chunk, AIMessage)
            and chunk.text
        ):
            yield chunk.text
    yield finish_turn(graph, config, conversation_id)
