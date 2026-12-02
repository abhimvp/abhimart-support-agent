from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime

from app.db import SessionLocal
from app.order_service import OrderNotFound, get_customer_order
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
def search_help_center(question: str) -> str:
    """Search abhimart's policies and help articles. Use it for any question about
    returns, refunds, shipping, cancellations, warranty, accounts, payments, gift cards,
    rewards or other store rules. Pass the customer's question in your own words."""
    with SessionLocal() as session:
        results = search_articles(session, question)
    return "\n\n".join(f"[{result.slug}]\n{result.content}" for result in results)


TOOLS = [lookup_order, search_help_center]
