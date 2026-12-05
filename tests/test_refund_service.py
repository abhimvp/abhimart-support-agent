from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import OrderEvent, Refund
from app.order_service import OrderNotFound, request_refund
from app.refund_policy import NotRefundable
from app.seed import seed

ASHA, BEN = 1001, 1002
BLENDER = 1042  # Asha, $89, delivered 2 days ago
OLD_LAPTOP = 1045  # Asha, $899, delivered 25 days ago
BEN_LAPTOP = 2001  # Ben, $899, delivered 5 days ago


def refunds(db, order_id):
    return db.scalars(select(Refund).where(Refund.order_id == order_id)).all()


def events(db, order_id):
    return [
        e.action
        for e in db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id))
    ]


def test_small_refund_is_approved_at_once(db):
    result = request_refund(db, BLENDER, ASHA, "unopened", "agent")
    assert result.created
    assert (result.refund.status, result.refund.amount) == (
        "approved",
        Decimal("89.00"),
    )
    assert events(db, BLENDER) == ["refund_approved"]


def test_refund_over_the_limit_waits_for_staff(db):
    result = request_refund(db, BEN_LAPTOP, BEN, "opened", "agent")
    assert (result.refund.status, result.refund.amount) == (
        "pending_review",
        Decimal("791.12"),
    )
    assert result.refund.decided_at is None
    assert events(db, BEN_LAPTOP) == ["refund_requested"]


def test_asking_again_returns_the_same_refund(db):
    first = request_refund(db, BLENDER, ASHA, "unopened", "agent")
    second = request_refund(db, BLENDER, ASHA, "damaged", "agent")
    assert not second.created
    assert second.refund.id == first.refund.id
    assert len(refunds(db, BLENDER)) == 1
    assert events(db, BLENDER) == ["refund_approved"]


def test_another_customers_order_is_not_found(db):
    with pytest.raises(OrderNotFound):
        request_refund(db, BEN_LAPTOP, ASHA, "damaged", "agent")
    assert refunds(db, BEN_LAPTOP) == []


def test_outside_the_window_creates_nothing(db):
    with pytest.raises(NotRefundable):
        request_refund(db, OLD_LAPTOP, ASHA, "unopened", "agent")
    assert refunds(db, OLD_LAPTOP) == []
    assert events(db, OLD_LAPTOP) == []


def test_database_refuses_a_second_active_refund(db):
    request_refund(db, BLENDER, ASHA, "unopened", "agent")
    db.add(
        Refund(
            order_id=BLENDER,
            customer_id=ASHA,
            condition="unopened",
            amount=Decimal("89.00"),
            restocking_fee=Decimal("0"),
            status="approved",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_a_rejected_refund_does_not_block_a_new_request(db):
    first = request_refund(db, BEN_LAPTOP, BEN, "opened", "agent")
    first.refund.status = "rejected"
    db.flush()
    assert request_refund(db, BEN_LAPTOP, BEN, "damaged", "agent").created


def test_seed_removes_refunds(db):
    request_refund(db, BLENDER, ASHA, "unopened", "agent")
    db.flush()
    seed(db)
    db.flush()
    assert refunds(db, BLENDER) == []
