"""The cancel pauses for the customer's confirmation, enforced by the graph, not the model.

Uses the stand-in agent from conftest.py, so no model is called and no data changes.
"""

from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from sqlalchemy import select

from app.models import Order, OrderEvent

ASHA = 1001


@pytest.fixture
def chat(stand_in_graph):
    config = {"configurable": {"customer_id": ASHA, "thread_id": str(uuid4())}}

    def send(order_id: int):
        return stand_in_graph.invoke({"messages": [HumanMessage(str(order_id))]}, config)

    def answer(value):
        return stand_in_graph.invoke(Command(resume=value), config)

    return send, answer


def status_and_events(db, order_id):
    db.expire_all()
    events = db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id)).all()
    return db.get(Order, order_id).status, len(events)


def test_cancel_waits_for_the_customer(chat, db):
    send, _ = chat
    result = send(1046)
    [pending] = result["__interrupt__"]
    assert pending.value["action"] == "cancel_order"
    assert pending.value["order"]["id"] == 1046
    assert status_and_events(db, 1046) == ("processing", 0)


def test_confirming_cancels_once(chat, db):
    send, answer = chat
    send(1046)
    result = answer(True)
    assert result["messages"][-1].text == "Order 1046 has been cancelled."
    assert status_and_events(db, 1046) == ("cancelled", 1)


@pytest.mark.parametrize("value", [False, "yes", "true", 1])
def test_anything_but_true_keeps_the_order(chat, db, value):
    send, answer = chat
    send(1046)
    result = answer(value)
    assert result["messages"][-1].text == (
        "The customer chose to keep order 1046. Nothing was changed."
    )
    assert status_and_events(db, 1046) == ("processing", 0)


def test_order_that_ships_while_waiting_is_not_cancelled(chat, db):
    send, answer = chat
    send(1046)
    db.get(Order, 1046).status = "shipped"
    db.flush()
    result = answer(True)
    assert result["messages"][-1].text == (
        "Order 1046 is shipped and can no longer be cancelled. Nothing was changed."
    )
    assert status_and_events(db, 1046) == ("shipped", 0)


@pytest.mark.parametrize("order_id", [1043, 2002])
def test_nothing_to_confirm_for_shipped_or_other_customers_orders(chat, db, order_id):
    send, _ = chat
    result = send(order_id)
    assert "__interrupt__" not in result
    assert result["messages"][-1].text.endswith("Nothing was changed.")
