import json
from typing import Literal

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.knowledge_service import search_articles
from app.models import Order, Refund
from app.order_service import (
    CANCELLABLE_STATUSES,
    OrderNotCancellable,
    OrderNotFound,
    ReturnSelection,
    cancel_customer_order,
    get_customer_order,
    list_customer_orders,
    quote_return,
)
from app.order_service import request_refund as create_refund
from app.refund_policy import Condition, NotRefundable
from app.schemas import OrderRead


@tool
def lookup_order(order_id: int, runtime: ToolRuntime) -> str:
    """Look up one of the logged-in customer's orders by its number."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so order details are unavailable."
    with SessionLocal() as session:
        try:
            order = get_customer_order(session, order_id, customer_id)
        except OrderNotFound:
            return "This customer has no order with that number."
        return OrderRead.model_validate(order).model_dump_json()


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
    """"order 1042", or "orders 1042 and 1047"."""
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
    return (
        f"The refund request of ${refund.amount} for {orders} has been "
        "sent to the support team, because refunds over "
        f"${settings.refund_review_threshold} need their approval. No money has been "
        "refunded yet."
    )


def whole_order(order: Order, condition: Condition) -> list[ReturnSelection]:
    """Every item of the order, in one condition. Until the customer can choose
    items (the next step), a refund covers the whole order."""
    return [
        ReturnSelection(order.id, item.product_id, item.quantity, condition)
        for item in order.items
    ]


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


@tool
def request_refund(
    order_id: int,
    condition: Literal["damaged", "unopened", "opened"],
    runtime: ToolRuntime,
) -> str:
    """Request a refund for one of the logged-in customer's delivered orders.
    condition is the state of the item in the customer's own words: damaged if it
    arrived damaged, otherwise unopened or opened. If the customer has not said,
    ask before calling. The amount is worked out from the order and the returns
    policy: never state an amount yourself. The customer is then shown the refund
    and confirms it or not themselves."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so refunds cannot be requested."

    # Everything that can say no is checked before pausing, so a refusal needs no
    # confirmation. Nothing is written here.
    with SessionLocal() as session:
        try:
            order = get_customer_order(session, order_id, customer_id)
            quote = quote_return(session, customer_id, whole_order(order, condition))
        except OrderNotFound:
            return "This customer has no order with that number. Nothing was changed."
        except NotRefundable as error:
            return f"{error} Nothing was changed."
        details = OrderRead.model_validate(order).model_dump(mode="json")

    # Amounts go in as strings: the pause is saved as JSON in the checkpoint, and
    # strings round-trip exactly. PendingAction turns them back into Decimals.
    confirmed = interrupt(
        {
            "action": "request_refund",
            "order": details,
            "refund": {
                "condition": condition,
                "amount": str(quote.amount),
                "restocking_fee": str(quote.restocking_fee),
                "needs_review": quote.needs_review,
            },
        }
    )
    if confirmed is not True:
        return (
            f"The customer chose not to request a refund for order {order_id}. "
            "Nothing was changed."
        )

    # This runs again from the top on resume, and create_refund re-checks
    # everything under the orders' row locks, so a change during the pause is caught.
    with SessionLocal() as session:
        try:
            order = get_customer_order(session, order_id, customer_id)
        except OrderNotFound:
            return "This customer has no order with that number. Nothing was changed."
        message = refund_for_agent(session, customer_id, whole_order(order, condition))
        session.commit()
    return message


@tool
def search_help_center(question: str) -> str:
    """Search abhimart's policies and help articles. Use it for any question about
    returns, refunds, shipping, cancellations, warranty, accounts, payments, gift cards,
    rewards or other store rules. Pass the customer's question in your own words."""
    with SessionLocal() as session:
        results = search_articles(session, question)
    return "\n\n".join(f"[{result.slug}]\n{result.section}" for result in results)


TOOLS = [lookup_order, list_orders, search_help_center, cancel_order, request_refund]
