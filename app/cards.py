"""Order cards and suggested replies for the chat, written by code, not the model.

A card shows an order the agent's tools used this turn, read again from the
database after the tools ran, so it shows the real status even if the reply gets
it wrong. Suggested replies are the next steps that order allows, sent as the
customer's own message when clicked, so they go through the agent and any
Confirm step like typed text.
"""

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.db import SessionLocal
from app.order_service import (
    CANCELLABLE_STATUSES,
    OrderNotFound,
    get_customer_order,
    returnable_items,
)
from app.schemas import OrderCard, OrderRead

MAX_CARDS = 3
MAX_SUGGESTIONS = 3


def this_turn(messages: list[BaseMessage]) -> list[BaseMessage]:
    """The messages after the customer's last message. A Confirm answer adds no
    message, so it still counts the tool call it answered."""
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            return messages[index + 1 :]
    return messages


def order_ids_used(messages: list[BaseMessage]) -> list[int]:
    """Order numbers in this turn's tool calls, first mention first. list_orders
    is left out: the side panel already lists every order."""
    ids: list[int] = []
    for message in this_turn(messages):
        if not isinstance(message, AIMessage):
            continue
        for call in message.tool_calls:
            args = call["args"]
            if call["name"] in ("lookup_order", "cancel_order", "contact_support"):
                found = [args.get("order_id")]
            elif call["name"] == "request_refund":
                found = [item.get("order_id") for item in args.get("items") or []]
            else:
                continue
            for order_id in found:
                if isinstance(order_id, int) and order_id not in ids:
                    ids.append(order_id)
    return ids


def order_cards(customer_id: int, messages: list[BaseMessage]) -> list[OrderCard]:
    """Cards for this customer's own orders only: a number the model got wrong, or
    another customer's order, gets no card."""
    ids = order_ids_used(messages)
    if not ids:
        return []
    cards = []
    with SessionLocal() as session:
        returnable = {item.order_id for item in returnable_items(session, customer_id)[0]}
        for order_id in ids:
            try:
                order = get_customer_order(session, order_id, customer_id)
            except OrderNotFound:
                continue
            cards.append(
                OrderCard(
                    order=OrderRead.model_validate(order),
                    can_cancel=order.status in CANCELLABLE_STATUSES,
                    can_return=order.id in returnable,
                )
            )
            if len(cards) == MAX_CARDS:
                break
    return cards


def suggestions_for(cards: list[OrderCard]) -> list[str]:
    """What the customer can do next with the orders on the cards."""
    replies = []
    for card in cards:
        if card.can_cancel:
            replies.append(f"Cancel order {card.order.id}")
        if card.can_return:
            replies.append(f"Return items from order {card.order.id}")
    return replies[:MAX_SUGGESTIONS]
