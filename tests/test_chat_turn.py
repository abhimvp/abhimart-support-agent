"""What /chat returns around a waiting cancel. Uses the stand-in agent from
conftest.py, so no model is called and no data changes."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.chat import NothingToConfirm, run_turn
from app.models import Order, OrderEvent

ASHA = 1001


@pytest.fixture
def turn(stand_in_graph):
    conversation = uuid4()
    return lambda **kwargs: run_turn(stand_in_graph, ASHA, conversation, **kwargs)


def events(db, order_id):
    return db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id)).all()


def test_cancel_request_returns_a_question_written_by_code(turn, db):
    response = turn(message="1046")
    assert response.pending_action.action == "cancel_order"
    assert response.pending_action.order.id == 1046
    assert response.reply == (
        "Cancel order 1046 (2 x Ridge Trail Backpack, total $118.00)? "
        "This cannot be undone. Choose Confirm to cancel it or Keep to keep it."
    )
    assert db.get(Order, 1046).status == "processing"


def test_confirm_true_cancels(turn, db):
    turn(message="1046")
    response = turn(confirm=True)
    assert response.pending_action is None
    assert response.reply == "Order 1046 has been cancelled."
    assert len(events(db, 1046)) == 1


def test_confirm_false_keeps_the_order(turn, db):
    turn(message="1046")
    response = turn(confirm=False)
    assert response.reply == "The customer chose to keep order 1046. Nothing was changed."
    assert db.get(Order, 1046).status == "processing"


def test_typing_instead_of_answering_keeps_the_order(turn, db):
    turn(message="1046")
    response = turn(message="yes please, I confirm")
    assert response.reply == "echo: yes please, I confirm"
    assert response.pending_action is None
    assert db.get(Order, 1046).status == "processing"
    assert events(db, 1046) == []


def test_answer_with_nothing_waiting_is_refused(turn):
    with pytest.raises(NothingToConfirm):
        turn(confirm=True)
