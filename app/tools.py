import json
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.order_service import (
    CANCELLABLE_STATUSES,
    OrderNotCancellable,
    OrderNotFound,
    cancel_customer_order,
    get_customer_order,
    list_customer_orders,
)
from app.schemas import OrderRead
from app.knowledge_service import search_articles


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


@tool
def search_help_center(question: str) -> str:
    """Search abhimart's policies and help articles. Use it for any question about
    returns, refunds, shipping, cancellations, warranty, accounts, payments, gift cards,
    rewards or other store rules. Pass the customer's question in your own words."""
    with SessionLocal() as session:
        results = search_articles(session, question)
    return "\n\n".join(f"[{result.slug}]\n{result.section}" for result in results)


TOOLS = [lookup_order, list_orders, search_help_center, cancel_order]
