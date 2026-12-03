import pytest
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Order
from app.order_service import (
    OrderNotCancellable,
    OrderNotFound,
    cancel_customer_order,
)

ASHA = 1001
ASHA_PROCESSING = 1046
ASHA_SHIPPED = 1043
ASHA_DELIVERED = 1042
BEN_PROCESSING = 2002


@pytest.fixture
def session():
    # Each test runs inside a transaction that is rolled back afterwards,
    # so cancelling the seeded orders never changes the database.
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    transaction.rollback()
    connection.close()


def test_cancels_own_processing_order(session):
    result = cancel_customer_order(session, ASHA_PROCESSING, ASHA)
    session.flush()
    assert not result.already_cancelled
    assert session.get(Order, ASHA_PROCESSING).status == "cancelled"


def test_cancelling_twice_is_safe(session):
    cancel_customer_order(session, ASHA_PROCESSING, ASHA)
    session.flush()
    result = cancel_customer_order(session, ASHA_PROCESSING, ASHA)
    assert result.already_cancelled
    assert result.order.status == "cancelled"


@pytest.mark.parametrize(
    ("order_id", "status"), [(ASHA_SHIPPED, "shipped"), (ASHA_DELIVERED, "delivered")]
)
def test_shipped_or_delivered_order_cannot_be_cancelled(session, order_id, status):
    with pytest.raises(OrderNotCancellable) as error:
        cancel_customer_order(session, order_id, ASHA)
    assert error.value.status == status
    assert session.get(Order, order_id).status == status


def test_cannot_cancel_another_customers_order(session):
    with pytest.raises(OrderNotFound):
        cancel_customer_order(session, BEN_PROCESSING, ASHA)
    assert session.get(Order, BEN_PROCESSING).status == "processing"


def test_unknown_order_is_not_found(session):
    with pytest.raises(OrderNotFound):
        cancel_customer_order(session, 9999, ASHA)
