from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import OrderEvent, Refund, RefundItem
from app.order_service import OrderNotFound, ReturnSelection, request_refund
from app.refund_policy import NotRefundable
from app.refund_review import decide_refund
from app.seed import seed

ASHA, BEN = 1001, 1002
BLENDER = 1042  # Asha, 1 x $89 blender, delivered 2 days ago
OLD_LAPTOP = 1045  # Asha, $899 laptop, delivered 25 days ago
MIXED = 1047  # Asha, 1 x $129 headphones + 2 x $20 T-shirts, delivered 4 days ago
BEN_LAPTOP = 2001  # Ben, $899 laptop, delivered 5 days ago
BLENDER_ID, LAPTOP_ID, HEADPHONES_ID, SHIRT_ID = 1, 2, 4, 5


def pick(order_id, product_id, quantity=1, condition="unopened"):
    return ReturnSelection(order_id, product_id, quantity, condition)


def refunds(db, customer_id):
    return db.scalars(select(Refund).where(Refund.customer_id == customer_id)).all()


def events(db, order_id):
    return [
        e.action
        for e in db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id))
    ]


def test_small_refund_is_approved_at_once(db):
    refund = request_refund(db, ASHA, [pick(BLENDER, BLENDER_ID)], "agent")
    assert (refund.status, refund.amount) == ("approved", Decimal("89.00"))
    assert events(db, BLENDER) == ["refund_approved"]


def test_refund_over_the_limit_waits_for_staff(db):
    refund = request_refund(
        db, BEN, [pick(BEN_LAPTOP, LAPTOP_ID, condition="opened")], "agent"
    )
    assert (refund.status, refund.amount) == ("pending_review", Decimal("791.12"))
    assert refund.decided_at is None
    assert events(db, BEN_LAPTOP) == ["refund_requested"]


def test_part_of_an_order_can_be_returned(db):
    refund = request_refund(db, ASHA, [pick(MIXED, SHIRT_ID, quantity=1)], "agent")
    assert refund.amount == Decimal("20.00")
    assert [(i.product_id, i.quantity) for i in refund.items] == [(SHIRT_ID, 1)]


def test_each_item_keeps_its_own_condition_and_fee(db):
    refund = request_refund(
        db,
        ASHA,
        [
            pick(MIXED, HEADPHONES_ID, condition="opened"),
            pick(MIXED, SHIRT_ID, quantity=2, condition="unopened"),
        ],
        "agent",
    )
    by_product = {i.product_id: (i.amount, i.restocking_fee) for i in refund.items}
    assert by_product == {
        HEADPHONES_ID: (Decimal("113.52"), Decimal("15.48")),
        SHIRT_ID: (Decimal("40.00"), Decimal("0.00")),
    }
    assert (refund.amount, refund.restocking_fee) == (
        Decimal("153.52"),
        Decimal("15.48"),
    )


def test_one_refund_can_cover_items_from_two_orders(db):
    refund = request_refund(
        db, ASHA, [pick(BLENDER, BLENDER_ID), pick(MIXED, SHIRT_ID)], "agent"
    )
    assert refund.amount == Decimal("109.00")
    assert events(db, BLENDER) == events(db, MIXED) == ["refund_approved"]


def test_staff_review_applies_to_the_whole_request(db):
    """Each order is under $200, but together they are $258: splitting a return
    across orders does not avoid review."""
    refund = request_refund(
        db,
        ASHA,
        [
            pick(BLENDER, BLENDER_ID),
            pick(MIXED, HEADPHONES_ID),
            pick(MIXED, SHIRT_ID, quantity=2),
        ],
        "agent",
    )
    assert (refund.status, refund.amount) == ("pending_review", Decimal("258.00"))


def test_cannot_return_more_than_was_bought(db):
    with pytest.raises(NotRefundable, match="Only 2 x Everyday Cotton T-Shirt"):
        request_refund(db, ASHA, [pick(MIXED, SHIRT_ID, quantity=3)], "agent")
    assert refunds(db, ASHA) == []


def test_only_what_is_left_can_be_returned_later(db):
    request_refund(db, ASHA, [pick(MIXED, SHIRT_ID, quantity=1)], "agent")
    with pytest.raises(NotRefundable, match="Only 1 x Everyday Cotton T-Shirt"):
        request_refund(db, ASHA, [pick(MIXED, SHIRT_ID, quantity=2)], "agent")
    assert request_refund(db, ASHA, [pick(MIXED, SHIRT_ID, quantity=1)], "agent")
    assert len(refunds(db, ASHA)) == 2


def test_asking_again_is_refused_and_changes_nothing(db):
    request_refund(db, ASHA, [pick(BLENDER, BLENDER_ID)], "agent")
    with pytest.raises(NotRefundable, match="already has a refund that is approved"):
        request_refund(db, ASHA, [pick(BLENDER, BLENDER_ID, condition="damaged")], "agent")
    assert len(refunds(db, ASHA)) == 1
    assert events(db, BLENDER) == ["refund_approved"]


def test_a_waiting_refund_also_blocks_a_second_one(db):
    request_refund(db, BEN, [pick(BEN_LAPTOP, LAPTOP_ID, condition="opened")], "agent")
    with pytest.raises(NotRefundable, match="waiting for approval"):
        request_refund(db, BEN, [pick(BEN_LAPTOP, LAPTOP_ID)], "agent")


def test_a_rejected_refund_does_not_block_a_new_request(db):
    first = request_refund(
        db, BEN, [pick(BEN_LAPTOP, LAPTOP_ID, condition="opened")], "agent"
    )
    decide_refund(db, first.id, staff_id=1, approve=False, reason="Needs photos.")
    assert request_refund(
        db, BEN, [pick(BEN_LAPTOP, LAPTOP_ID, condition="damaged")], "agent"
    )


def test_another_customers_order_is_not_found(db):
    with pytest.raises(OrderNotFound):
        request_refund(db, ASHA, [pick(BEN_LAPTOP, LAPTOP_ID)], "agent")
    assert refunds(db, ASHA) == refunds(db, BEN) == []


def test_an_item_that_is_not_on_the_order_is_refused(db):
    with pytest.raises(NotRefundable, match="does not include that item"):
        request_refund(db, ASHA, [pick(BLENDER, LAPTOP_ID)], "agent")


def test_one_ineligible_item_refuses_the_whole_request(db):
    with pytest.raises(NotRefundable, match="21-day"):
        request_refund(
            db, ASHA, [pick(BLENDER, BLENDER_ID), pick(OLD_LAPTOP, LAPTOP_ID)], "agent"
        )
    assert refunds(db, ASHA) == []
    assert events(db, BLENDER) == events(db, OLD_LAPTOP) == []


def test_the_same_item_twice_in_one_request_is_refused(db):
    with pytest.raises(NotRefundable, match="chosen twice"):
        request_refund(
            db, ASHA, [pick(MIXED, SHIRT_ID), pick(MIXED, SHIRT_ID)], "agent"
        )


def test_database_refuses_an_item_that_is_not_on_the_order(db):
    refund = request_refund(db, ASHA, [pick(BLENDER, BLENDER_ID)], "agent")
    db.add(
        RefundItem(
            refund_id=refund.id,
            order_id=BLENDER,
            product_id=LAPTOP_ID,
            quantity=1,
            condition="unopened",
            amount=Decimal("899.00"),
            restocking_fee=Decimal("0"),
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_seed_removes_refunds_and_their_items(db):
    request_refund(db, ASHA, [pick(BLENDER, BLENDER_ID)], "agent")
    db.flush()
    seed(db)
    db.flush()
    assert refunds(db, ASHA) == []
    assert db.scalars(select(RefundItem)).all() == []
