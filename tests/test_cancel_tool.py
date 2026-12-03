"""What the agent's cancel tool reports. Uses the rolled-back `db` session, no model calls."""

from sqlalchemy import select

from app.models import Order, OrderEvent
from app.tools import cancel_for_agent

ASHA = 1001


def test_cancels_and_logs_the_agent_as_actor(db):
    assert cancel_for_agent(db, 1046, ASHA) == "Order 1046 has been cancelled."
    db.flush()
    assert db.get(Order, 1046).status == "cancelled"
    [event] = db.scalars(select(OrderEvent).where(OrderEvent.order_id == 1046)).all()
    assert event.actor == "agent"


def test_repeat_says_nothing_changed(db):
    cancel_for_agent(db, 1046, ASHA)
    db.flush()
    assert cancel_for_agent(db, 1046, ASHA) == (
        "Order 1046 was already cancelled. Nothing was changed."
    )


def test_shipped_order_is_refused(db):
    assert cancel_for_agent(db, 1043, ASHA) == (
        "Order 1043 is shipped and can no longer be cancelled. Nothing was changed."
    )


def test_another_customers_order_is_not_found(db):
    assert cancel_for_agent(db, 2002, ASHA) == (
        "This customer has no order with that number. Nothing was changed."
    )
    assert db.get(Order, 2002).status == "processing"
