import json

from app.tools import orders_for_agent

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
