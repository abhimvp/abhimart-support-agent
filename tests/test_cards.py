"""Order cards and suggested replies, written by code from the database. Uses the
stand-in agent from conftest.py, so no model is called and no data changes."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.cards import order_ids_used
from app.chat import run_turn

ASHA = 1001


@pytest.fixture
def turn(stand_in_graph):
    conversation = uuid4()
    return lambda **kwargs: run_turn(stand_in_graph, ASHA, conversation, **kwargs)


def call(name, args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c-{name}"}])


def test_order_ids_come_from_this_turns_tool_calls_only():
    messages = [
        HumanMessage("where is 1042?"),
        call("lookup_order", {"order_id": 1042}),
        HumanMessage("and my other orders?"),
        call("list_orders", {}),
        call("lookup_order", {"order_id": 1043}),
        call("request_refund", {"items": [{"order_id": 1047, "product_id": 4},
                                          {"order_id": 1043, "product_id": 3}]}),
        call("contact_support", {"topic": "other", "summary": "s", "order_id": None}),
    ]
    assert order_ids_used(messages) == [1043, 1047]


def test_a_reply_with_no_order_tool_has_no_cards(turn):
    response = turn(message="hello")
    assert response.cards == []
    assert response.suggestions == []


def test_a_waiting_action_has_no_cards(turn):
    response = turn(message="1046")
    assert response.pending_action is not None
    assert response.cards == []


def test_keep_shows_the_order_still_cancellable(turn):
    turn(message="1046")
    response = turn(confirm=False)
    [card] = response.cards
    assert card.order.id == 1046
    assert card.order.status == "processing"
    assert card.can_cancel and not card.can_return
    assert response.suggestions == ["Cancel order 1046"]


def test_confirm_shows_the_status_from_the_database(turn):
    turn(message="1046")
    response = turn(confirm=True)
    [card] = response.cards
    assert card.order.status == "cancelled"
    assert not card.can_cancel and not card.can_return
    assert response.suggestions == []


def test_a_delivered_order_in_its_window_suggests_a_return(turn):
    response = turn(message="support 1047")
    [card] = response.cards
    assert card.can_return and not card.can_cancel
    assert response.suggestions == ["Return items from order 1047"]


def test_an_order_past_its_return_window_suggests_nothing(turn):
    response = turn(message="support 1045")
    [card] = response.cards
    assert not card.can_return
    assert response.suggestions == []


def test_another_customers_order_gets_no_card(turn):
    response = turn(message="2002")  # Ben's order: the tool finds nothing
    assert response.pending_action is None
    assert response.cards == []


def test_the_tool_result_is_not_needed_for_a_card():
    """Cards come from the call's order number and the database, not from what
    a tool or the model wrote."""
    messages = [
        HumanMessage("1042"),
        call("lookup_order", {"order_id": 1042}),
        ToolMessage("anything at all", tool_call_id="c-lookup_order"),
        AIMessage("It was cancelled."),  # wrong: the card still says delivered
    ]
    assert order_ids_used(messages) == [1042]
