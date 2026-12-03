from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.order_service import (
    OrderNotCancellable,
    OrderNotFound,
    cancel_customer_order,
    get_customer_order,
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
    processing can be cancelled."""
    customer_id = runtime.config.get("configurable", {}).get("customer_id")
    if customer_id is None:
        return "The customer is not logged in, so orders cannot be cancelled."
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


TOOLS = [lookup_order, search_help_center, cancel_order]
