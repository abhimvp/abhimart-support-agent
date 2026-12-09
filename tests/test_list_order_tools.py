import json

from app.order_service import cancel_customer_order
from app.tools import order_for_agent, orders_for_agent

ASHA = 1001
BEN = 1002


def test_lists_only_this_customers_orders_newest_first(db):
    asha = [order["id"] for order in json.loads(orders_for_agent(db, ASHA))]
    ben = [order["id"] for order in json.loads(orders_for_agent(db, BEN))]
    assert asha == [1046, 1043, 1042, 1047, 1045]
    assert ben == [2002, 2001]


def test_summary_has_items_status_and_total(db):
    newest = json.loads(orders_for_agent(db, ASHA))[0]
    assert newest["status"] == "processing"
    assert newest["items"] == ["2 x Ridge Trail Backpack"]
    assert newest["total"] == "118.00"
    assert set(newest) == {"id", "status", "placed_on", "items", "total"}


def test_customer_with_no_orders(db):
    assert orders_for_agent(db, 999999) == "This customer has no orders."


def test_one_order_starts_with_a_plain_status_sentence(db):
    text = order_for_agent(db, 1046, 1001)
    first, details = text.split("\n", 1)
    assert first == "Order 1046 is processing: it has not been cancelled or shipped yet."
    assert '"status":"processing"' in details


def test_a_cancelled_order_says_so(db):
    cancel_customer_order(db, 1046, 1001, actor="agent")
    db.flush()
    assert order_for_agent(db, 1046, 1001).startswith("Order 1046 has been cancelled.")


def test_another_customers_order_is_not_found(db):
    assert order_for_agent(db, 2001, ASHA) == (
        "This customer has no order with that number."
    )
