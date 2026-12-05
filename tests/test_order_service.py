import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.seed import seed
from app.db import engine
from app.models import Order, OrderEvent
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


def events(session, order_id):
    return session.scalars(
        select(OrderEvent).where(OrderEvent.order_id == order_id)
    ).all()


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
    result = cancel_customer_order(session, ASHA_PROCESSING, ASHA, "api")
    session.flush()
    assert not result.already_cancelled
    assert session.get(Order, ASHA_PROCESSING).status == "cancelled"


def test_cancelling_twice_is_safe(session):
    cancel_customer_order(session, ASHA_PROCESSING, ASHA, "api")
    session.flush()
    result = cancel_customer_order(session, ASHA_PROCESSING, ASHA, "api")
    assert result.already_cancelled
    assert result.order.status == "cancelled"


@pytest.mark.parametrize(
    ("order_id", "status"), [(ASHA_SHIPPED, "shipped"), (ASHA_DELIVERED, "delivered")]
)
def test_shipped_or_delivered_order_cannot_be_cancelled(session, order_id, status):
    with pytest.raises(OrderNotCancellable) as error:
        cancel_customer_order(session, order_id, ASHA, "api")
    assert error.value.status == status
    assert session.get(Order, order_id).status == status


def test_cannot_cancel_another_customers_order(session):
    with pytest.raises(OrderNotFound):
        cancel_customer_order(session, BEN_PROCESSING, ASHA, "api")
    assert session.get(Order, BEN_PROCESSING).status == "processing"


def test_unknown_order_is_not_found(session):
    with pytest.raises(OrderNotFound):
        cancel_customer_order(session, 9999, ASHA, "api")


def test_cancel_records_one_event(session):
    cancel_customer_order(session, ASHA_PROCESSING, ASHA, "agent")
    session.flush()
    [event] = events(session, ASHA_PROCESSING)
    assert (event.action, event.actor, event.customer_id) == (
        "cancelled",
        "agent",
        ASHA,
    )
    assert event.created_at is not None


def test_retry_does_not_record_a_second_event(session):
    cancel_customer_order(session, ASHA_PROCESSING, ASHA, "agent")
    session.flush()
    cancel_customer_order(session, ASHA_PROCESSING, ASHA, "agent")
    session.flush()
    assert len(events(session, ASHA_PROCESSING)) == 1


def test_refused_cancel_records_nothing(session):
    with pytest.raises(OrderNotCancellable):
        cancel_customer_order(session, ASHA_SHIPPED, ASHA, "agent")
    session.flush()
    assert events(session, ASHA_SHIPPED) == []


def test_database_rejects_an_unknown_actor(session):
    cancel_customer_order(session, ASHA_PROCESSING, ASHA, "someone")
    with pytest.raises(IntegrityError):
        session.flush()


def test_seed_resets_orders_and_their_action_log(session):
    cancel_customer_order(session, ASHA_PROCESSING, ASHA, "agent")
    session.flush()
    seed(session)
    session.flush()
    assert session.get(Order, ASHA_PROCESSING).status == "processing"
    assert events(session, ASHA_PROCESSING) == []
