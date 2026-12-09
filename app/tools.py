import json
import re
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.knowledge_service import search_articles
from app.models import Refund, SupportTicket
from app.order_service import (
    CANCELLABLE_STATUSES,
    OrderNotCancellable,
    OrderNotFound,
    ReturnableItem,
    ReturnQuote,
    ReturnSelection,
    cancel_customer_order,
    get_customer_order,
    list_customer_orders,
    quote_return,
    returnable_items,
)
from app.order_service import request_refund as create_refund
from app.refund_policy import NotRefundable
from app.refund_review import list_customer_refunds
from app.schemas import OrderRead
from app.support_service import (
    MAX_OPEN_TICKETS,
    TooManyOpenTickets,
    list_customer_tickets,
    open_ticket,
)


@tool
def lookup_order(order_id: int, runtime: ToolRuntime) -> str:
    """Look up one of the logged-in customer's orders by its number."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so order details are unavailable."
    with SessionLocal() as session:
        return order_for_agent(session, order_id, customer_id)


STATUS_SENTENCES = {
    "processing": "is processing: it has not been cancelled or shipped yet",
    "shipped": "has shipped and is not delivered yet. It has not been cancelled",
    "delivered": "has been delivered. It has not been cancelled",
    "cancelled": "has been cancelled",
}


def order_for_agent(session: Session, order_id: int, customer_id: int) -> str:
    """One plain sentence on the order's status, written by code, then its details.
    The sentence is there because the model did not read "processing" in the JSON
    as "not cancelled" when a customer thanked it for a cancellation."""
    try:
        order = get_customer_order(session, order_id, customer_id)
    except OrderNotFound:
        return "This customer has no order with that number."
    status = STATUS_SENTENCES.get(order.status, f"has status {order.status}")
    details = OrderRead.model_validate(order).model_dump_json()
    return f"Order {order.id} {status}.\n{details}"


@tool
def list_orders(runtime: ToolRuntime) -> str:
    """List the logged-in customer's most recent orders, newest first, with status,
    date, items and total. Use it when the customer asks about their orders without
    giving an order number. Use lookup_order for the full details of one order."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so their orders are unavailable."
    with SessionLocal() as session:
        return orders_for_agent(session, customer_id)


def orders_for_agent(session: Session, customer_id: int) -> str:
    """A short summary of the customer's 10 most recent orders, newest first.

    Only what is needed to answer "what did I order?"; lookup_order gives the full
    details of one order. Kept apart from the tool so tests can run it in a
    rolled-back session.
    """
    orders = list_customer_orders(session, customer_id, limit=10)
    if not orders:
        return "This customer has no orders."
    return json.dumps(
        [
            {
                "id": order.id,
                "status": order.status,
                "placed_on": order.placed_at.date().isoformat(),
                "items": [
                    f"{item.quantity} x {item.product.name}" for item in order.items
                ],
                "total": str(order.total),
            }
            for order in orders
        ]
    )


def cancel_for_agent(session: Session, order_id: int, customer_id: int) -> str:
    """Runs the cancel and says what happened, in words the model can relay.

    Kept apart from the tool so tests can run it in a rolled-back session. The
    caller commits.
    """
    try:
        result = cancel_customer_order(session, order_id, customer_id, actor="agent")
    except OrderNotFound:
        return "This customer has no order with that number. Nothing was changed."
    except OrderNotCancellable as error:
        return f"Order {order_id} is {error.status} and can no longer be cancelled. Nothing was changed."
    if result.already_cancelled:
        return f"Order {order_id} was already cancelled. Nothing was changed."
    return f"Order {order_id} has been cancelled."


@tool
def cancel_order(order_id: int, runtime: ToolRuntime) -> str:
    """Cancel one of the logged-in customer's orders. Only orders that are still
    processing can be cancelled. Call it as soon as the customer asks to cancel:
    the customer is then shown the order and confirms or keeps it themselves."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so orders cannot be cancelled."

    with SessionLocal() as session:
        try:
            order = get_customer_order(session, order_id, customer_id)
        except OrderNotFound:
            return "This customer has no order with that number. Nothing was changed."
        if order.status not in CANCELLABLE_STATUSES:
            # Shipped, delivered or already cancelled: nothing to confirm.
            return cancel_for_agent(session, order_id, customer_id)
        details = OrderRead.model_validate(order).model_dump(mode="json")

    # The graph stops here and saves its state. It continues only when the
    # conversation is resumed with the customer's answer from a Confirm or Keep
    # button. On resume this function runs again from the top, so the order is
    # looked up again and a change in the meantime (it shipped) is caught.
    confirmed = interrupt({"action": "cancel_order", "order": details})
    if confirmed is not True:
        return f"The customer chose to keep order {order_id}. Nothing was changed."

    with SessionLocal() as session:
        message = cancel_for_agent(session, order_id, customer_id)
        session.commit()
    return message


def orders_label(order_ids: list[int]) -> str:
    """ "order 1042", or "orders 1042 and 1047"."""
    if len(order_ids) == 1:
        return f"order {order_ids[0]}"
    return "orders " + ", ".join(map(str, order_ids[:-1])) + f" and {order_ids[-1]}"


def describe_refund(refund: Refund) -> str:
    """What happened, in words the model can relay. Never says money was sent."""
    orders = orders_label(sorted({item.order_id for item in refund.items}))
    if refund.status == "approved":
        return (
            f"A refund of ${refund.amount} for {orders} has been approved. "
            "It is paid to the original payment method within 4 business days of the "
            "return being received."
        )
    if refund.status == "rejected":
        return (
            f"The refund request of ${refund.amount} for {orders} was not approved by "
            f"the support team. Their reason: {refund.decision_reason} "
            "No money has been refunded."
        )
    return (
        f"The refund request of ${refund.amount} for {orders} has been "
        "sent to the support team, because refunds over "
        f"${settings.refund_review_threshold} need their approval. No money has been "
        "refunded yet."
    )


def refund_for_agent(
    session: Session, customer_id: int, selections: list[ReturnSelection]
) -> str:
    """Creates the refund and says what happened, in words the model can relay.

    Kept apart from the tool so tests can run it in a rolled-back session. The
    caller commits.
    """
    try:
        refund = create_refund(session, customer_id, selections, actor="agent")
    except OrderNotFound:
        return "This customer has no order with that number. Nothing was changed."
    except NotRefundable as error:
        return f"{error} Nothing was changed."
    return describe_refund(refund)


def returnable_for_agent(session: Session, customer_id: int) -> str:
    """The customer's returnable items, and the ones that cannot be returned with
    the reason, as JSON. Kept apart from the tool so tests can run it."""
    returnable, not_returnable = returnable_items(session, customer_id)
    return json.dumps(
        {
            "returnable": [
                {
                    "order_id": item.order_id,
                    "product_id": item.product_id,
                    "item": item.name,
                    "category": item.category,
                    "can_return": item.quantity_left,
                    "return_by": item.return_by.date().isoformat(),
                    **(
                        {"opened_return_by": item.opened_return_by.date().isoformat()}
                        if item.opened_return_by != item.return_by
                        else {}
                    ),
                }
                for item in returnable
            ],
            "not_returnable": [
                {"order_id": item.order_id, "item": item.name, "reason": item.reason}
                for item in not_returnable
            ],
        }
    )


@tool
def list_returnable_items(runtime: ToolRuntime) -> str:
    """List the items from the logged-in customer's recent orders that can be
    returned, how many, and until when, and the items that cannot, with the
    reason. Use it to find the items the customer means before request_refund,
    and to explain why an item cannot be returned."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so their orders are unavailable."
    with SessionLocal() as session:
        return returnable_for_agent(session, customer_id)


class ItemRef(BaseModel):
    """One item on one of the customer's orders, as list_returnable_items gives it."""

    order_id: int
    product_id: int


def form_item(item: ReturnableItem, suggested: bool) -> dict:
    return {
        "order_id": item.order_id,
        "product_id": item.product_id,
        "name": item.name,
        "category": item.category,
        # Strings and ISO dates: the pause is saved as JSON in the checkpoint.
        "unit_price": str(item.unit_price),
        "quantity_left": item.quantity_left,
        "return_by": item.return_by.isoformat(),
        "opened_return_by": item.opened_return_by.isoformat(),
        "suggested": suggested,
    }


def quote_for_customer(quote: ReturnQuote) -> dict:
    return {
        "items": [
            {
                "order_id": item.selection.order_id,
                "product_id": item.selection.product_id,
                "name": item.product_name,
                "quantity": item.selection.quantity,
                "condition": item.selection.condition,
                "amount": str(item.quote.amount),
                "restocking_fee": str(item.quote.restocking_fee),
            }
            for item in quote.items
        ],
        "amount": str(quote.amount),
        "restocking_fee": str(quote.restocking_fee),
        "needs_review": quote.needs_review,
    }


@tool
def request_refund(items: list[ItemRef], runtime: ToolRuntime) -> str:
    """Start a return and refund for the logged-in customer. items are the ones
    the customer seems to mean, from list_returnable_items, or an empty list if
    you are not sure. The customer is then shown every item they can return, with
    yours already ticked, picks the items, how many and the condition of each
    themselves, and confirms the amount. Never ask for the condition or quantity
    first, and never state an amount yourself."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so refunds cannot be requested."

    # On every resume this runs again from the top, and each interrupt() returns
    # the answer it got the first time, in order: first the picked items, then
    # Confirm or Not now.
    with SessionLocal() as session:
        returnable, _ = returnable_items(session, customer_id)
    if not returnable:
        return (
            "None of this customer's recent orders has an item that can be returned. "
            "list_returnable_items gives the reasons. Nothing was changed."
        )

    # Pause 1: the customer picks. The model's guesses are only pre-ticked boxes.
    suggested = {(ref.order_id, ref.product_id) for ref in items}
    picked = interrupt(
        {
            "action": "select_refund_items",
            "items": [
                form_item(item, (item.order_id, item.product_id) in suggested)
                for item in returnable
            ],
        }
    )
    # Each result says what the customer did. The model never sees the form, so
    # without this it tells them a form is coming after it has closed.
    if not picked:
        return (
            "The customer closed the return form without choosing any items. "
            "Nothing was changed."
        )

    # Only items that were offered: a crafted request cannot add others.
    offered = {(item.order_id, item.product_id) for item in returnable}
    selections = [ReturnSelection(**choice) for choice in picked]
    if any((s.order_id, s.product_id) not in offered for s in selections):
        return "That item cannot be returned. Nothing was changed."
    with SessionLocal() as session:
        try:
            quote = quote_return(session, customer_id, selections)
        except OrderNotFound:
            return "This customer has no order with that number. Nothing was changed."
        except NotRefundable as error:
            return f"{error} Nothing was changed."

    # Pause 2: the customer sees the amounts, worked out by code, and confirms.
    confirmed = interrupt(
        {"action": "request_refund", "refund": quote_for_customer(quote)}
    )
    if confirmed is not True:
        return (
            "The customer picked items in the return form, saw the amount and "
            "chose not to request the refund. Nothing was changed."
        )

    # create_refund checks everything again under the orders' row locks, so a
    # change during the pauses is caught.
    with SessionLocal() as session:
        message = refund_for_agent(session, customer_id, selections)
        session.commit()
    return (
        "The customer picked the items in the return form and confirmed the "
        f"amount. {message}"
    )


@tool
def search_help_center(question: str) -> str:
    """Search abhimart's policies and help articles. Use it for any question about
    returns, refunds, shipping, cancellations, warranty, accounts, payments, gift cards,
    rewards or other store rules. Pass the customer's question in your own words."""
    with SessionLocal() as session:
        results = search_articles(session, question)
    return "\n\n".join(f"[{result.slug}]\n{result.section}" for result in results)


CUSTOMER_MESSAGES_KEPT = 5
CUSTOMER_MESSAGE_LIMIT = 1000


def customer_words(messages: list) -> str:
    """The customer's own last messages, copied as they wrote them, so the ticket
    never depends on the model's retelling."""
    said = [m.text for m in messages if isinstance(m, HumanMessage)]
    return "\n\n".join(
        text[:CUSTOMER_MESSAGE_LIMIT] for text in said[-CUSTOMER_MESSAGES_KEPT:]
    )


def numbers_the_customer_saw(messages: list) -> set[int]:
    """Every number in the customer's own messages and in the agent's replies
    before the customer's last message: numbers the customer gave, or was shown
    and could confirm. Numbers only in tool results, or in what the agent writes
    in the turn it acts, do not count."""
    last_human = max(
        (i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1
    )
    seen = [
        m.text
        for i, m in enumerate(messages)
        if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and i < last_human)
    ]
    return {int(number) for text in seen for number in re.findall(r"\d+", text)}


def ticket_for_agent(
    session: Session,
    customer_id: int,
    conversation: str,
    topic: str,
    summary: str,
    messages: list,
    order_id: int | None,
) -> str:
    """Opens the ticket and says what happened, in words the model can relay.
    Kept apart from the tool so tests can run it. The caller commits.

    An order the customer never gave or was shown is dropped, so the ticket opens
    about no order: the model once picked one from list_orders by itself."""
    guessed = order_id is not None and order_id not in numbers_the_customer_saw(
        messages
    )
    if guessed:
        order_id = None
    try:
        result = open_ticket(
            session,
            customer_id,
            conversation,
            topic,
            summary,
            customer_words(messages),
            order_id,
        )
    except OrderNotFound:
        return (
            "This customer has no order with that number. No ticket was opened. "
            "Ask the customer which of their orders they mean; do not pick one."
        )
    except TooManyOpenTickets:
        return (
            f"This customer already has {MAX_OPEN_TICKETS} open tickets, so no new "
            "one was opened. The support team will answer those first, and the answers "
            "appear under the customer's support tickets."
        )
    if result.already_open:
        return (
            f"Ticket {result.ticket.id} is already open for this conversation, so no "
            "new one was opened. The support team will see it, and the answer appears "
            "under the customer's support tickets."
        )
    about = f" about order {order_id}" if order_id is not None else ""
    if guessed:
        about = (
            ". It is not linked to an order, because the customer did not give an "
            "order number; do not tell them it is about an order"
        )
    return (
        f"Ticket {result.ticket.id} was opened{about}. A person from the support team will "
        "look at it, and the customer can see its status and the answer under their "
        "support tickets. Nobody will email, call or contact the customer about it, and "
        "there is no time by which it will be answered. No decision has been made yet, "
        "and nothing else was changed."
    )


@tool
def contact_support(
    topic: Literal["refund_exception", "damaged_item", "delivery_problem", "other"],
    summary: str,
    runtime: ToolRuntime,
    order_id: int | None = None,
) -> str:
    """Hand the case to a person on the support team by opening a ticket. Use it
    only when the customer asks for a person, accepts your offer to pass something
    on, or still asks for an exception after being told why the rules do not allow
    it, such as a return after the window. A damaged item is a normal return: use
    list_returnable_items and request_refund, not this. summary is one or two sentences for the
    support team on what the customer wants. order_id is the order it is about, if
    any: only a number the customer gave or confirmed. topic refund_exception is any
    return or refund the rules do not allow, such as a return after the window.
    The customer's own messages are attached automatically."""
    configurable = runtime.config.get("configurable", {})
    customer_id = configurable.get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so no ticket can be opened."
    with SessionLocal() as session:
        message = ticket_for_agent(
            session,
            customer_id,
            configurable.get("thread_id", ""),
            topic,
            summary,
            runtime.state["messages"],
            order_id,
        )
        session.commit()
    return message


def describe_ticket(ticket: SupportTicket) -> str:
    about = f" about order {ticket.order_id}" if ticket.order_id else ""
    if ticket.status == "closed":
        return (
            f"Ticket {ticket.id}{about} is closed. The support team's answer: "
            f"{ticket.resolution}"
        )
    return (
        f"Ticket {ticket.id}{about} is open: a person from the support team has not "
        "answered it yet."
    )


def requests_for_agent(session: Session, customer_id: int) -> str:
    """Every refund and ticket this customer has, in words the model can relay.
    Says plainly when there are none, so the model has nothing to fill in."""
    lines = []
    refunds = list_customer_refunds(session, customer_id)
    if not refunds:
        lines.append("This customer has no refunds.")
    for refund in refunds:
        items = ", ".join(
            f"{item.quantity} x {item.order_item.product.name} ({item.condition})"
            for item in refund.items
        )
        requested = refund.created_at.date().isoformat()
        lines.append(
            f"Refund {refund.id}, requested {requested}, for {items}. "
            + describe_refund(refund)
        )
    tickets = list_customer_tickets(session, customer_id)
    if not tickets:
        lines.append("This customer has no support tickets.")
    lines.extend(describe_ticket(ticket) for ticket in tickets)
    return "\n".join(lines)


@tool
def check_my_requests(runtime: ToolRuntime) -> str:
    """List the logged-in customer's refunds and support tickets with their status.
    Use it when the customer asks about a refund or ticket they already have, or says
    a refund was already requested or given. It only reads and changes nothing. If
    it shows no refund or ticket, there is none. Whether an order was cancelled is its
    status: use lookup_order for that."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so their refunds and tickets are unavailable."
    with SessionLocal() as session:
        return requests_for_agent(session, customer_id)


TOOLS = [
    lookup_order,
    list_orders,
    search_help_center,
    cancel_order,
    list_returnable_items,
    request_refund,
    contact_support,
    check_my_requests,
]
