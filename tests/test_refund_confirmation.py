"""The refund flow through run_turn, with the stand-in agent: no model calls,
and the database is rolled back."""

from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.chat import run_turn
from app.models import Refund, RefundItem

ASHA, BEN = 1001, 1002


def refunds(db, order_id):
    return db.scalars(
        select(Refund).where(Refund.items.any(RefundItem.order_id == order_id))
    ).all()


def conversation(graph, customer_id):
    conversation_id = uuid4()
    return lambda **kwargs: run_turn(graph, customer_id, conversation_id, **kwargs)


def test_refund_waits_for_the_customer_with_a_quote_written_by_code(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    response = turn(message="refund 1042 unopened")
    assert response.pending_action.action == "request_refund"
    assert response.pending_action.refund.amount == Decimal("89.00")
    assert not response.pending_action.refund.needs_review
    assert response.reply == (
        "Request a refund of $89.00 for order 1042 (1 x Whirl 500 Blender, unopened)? "
        "Choose Confirm to request it or Not now to leave it."
    )
    assert refunds(db, 1042) == []


def test_confirm_approves_a_small_refund(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042 unopened")
    response = turn(confirm=True)
    assert response.reply.startswith(
        "A refund of $89.00 for order 1042 has been approved."
    )
    assert [r.status for r in refunds(db, 1042)] == ["approved"]


def test_not_now_creates_nothing(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042 unopened")
    response = turn(confirm=False)
    assert "chose not to request a refund" in response.reply
    assert refunds(db, 1042) == []


def test_large_refund_shows_the_fee_and_goes_to_staff(stand_in_graph, db):
    turn = conversation(stand_in_graph, BEN)
    response = turn(message="refund 2001 opened")
    assert response.pending_action.refund.needs_review
    assert "$791.12" in response.reply
    assert "$107.88 restocking fee" in response.reply
    assert "approved by our support team" in response.reply
    response = turn(confirm=True)
    assert "No money has been refunded yet." in response.reply
    assert [r.status for r in refunds(db, 2001)] == ["pending_review"]


def test_ineligible_order_is_refused_without_pausing(stand_in_graph, db):
    response = conversation(stand_in_graph, ASHA)(message="refund 1045 unopened")
    assert response.pending_action is None
    assert "21-day return window" in response.reply
    assert "Nothing was changed." in response.reply


def test_second_request_reports_the_existing_refund(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042 unopened")
    turn(confirm=True)
    response = turn(message="refund 1042 damaged")
    assert response.pending_action is None
    assert response.reply == (
        "The Whirl 500 Blender from order 1042 already has a refund that is approved. "
        "Nothing was changed."
    )
    assert len(refunds(db, 1042)) == 1


def test_a_whole_order_refund_covers_every_item(stand_in_graph, db):
    """Until the customer can choose items, the tool refunds the whole order, each
    item with its own fee: only the opened headphones pay one."""
    turn = conversation(stand_in_graph, ASHA)
    response = turn(message="refund 1047 opened")
    assert response.pending_action.refund.amount == Decimal("153.52")
    assert "$15.48 restocking fee" in response.reply
    turn(confirm=True)
    [refund] = refunds(db, 1047)
    assert sorted((i.product_id, i.quantity) for i in refund.items) == [(4, 1), (5, 2)]


def test_another_customers_order_is_not_found(stand_in_graph, db):
    response = conversation(stand_in_graph, ASHA)(message="refund 2001 damaged")
    assert response.pending_action is None
    assert "no order with that number" in response.reply
    assert refunds(db, 2001) == []
