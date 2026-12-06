"""The return flow through run_turn, with the stand-in agent: no model calls, and
the database is rolled back.

"refund 1047:4" starts a return with order 1047's product 4 suggested. The
customer then answers the form with a selection, and the summary with confirm.
"""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.chat import AnswerDoesNotFit, NothingToConfirm, run_turn
from app.models import Refund, RefundItem
from app.tools import returnable_for_agent

ASHA, BEN = 1001, 1002
BLENDER, LAPTOP, HEADPHONES, SHIRT = 1, 2, 4, 5


def pick(order_id, product_id, quantity=1, condition="unopened"):
    return {
        "order_id": order_id,
        "product_id": product_id,
        "quantity": quantity,
        "condition": condition,
    }


def refunds(db, order_id):
    return db.scalars(
        select(Refund).where(Refund.items.any(RefundItem.order_id == order_id))
    ).all()


def conversation(graph, customer_id):
    conversation_id = uuid4()
    return lambda **kwargs: run_turn(graph, customer_id, conversation_id, **kwargs)


def test_the_form_offers_only_returnable_items_with_the_agents_guess_ticked(
    stand_in_graph, db
):
    response = conversation(stand_in_graph, ASHA)(message="refund 1047:4")
    pending = response.pending_action
    assert pending.action == "select_refund_items"
    offered = {(i.order_id, i.product_id): i for i in pending.items}
    # 1045 is past its window, 1043 has not arrived, 1046 has not shipped.
    assert set(offered) == {(1042, BLENDER), (1047, HEADPHONES), (1047, SHIRT)}
    assert [key for key, i in offered.items() if i.suggested] == [(1047, HEADPHONES)]
    assert offered[(1047, SHIRT)].quantity_left == 2
    assert response.reply.startswith("Which items would you like to return?")
    assert refunds(db, 1047) == []


def test_the_summary_is_written_by_code_from_the_picked_items(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1047:4 1047:5")
    response = turn(
        selection=[pick(1047, HEADPHONES, condition="opened"), pick(1047, SHIRT)]
    )
    assert response.pending_action.action == "request_refund"
    assert response.pending_action.refund.amount == Decimal("133.52")
    assert response.reply == (
        "Request a refund of $133.52 for:\n\n"
        "- 1 x Pulse Wireless Headphones, order 1047 (opened): $113.52 after a "
        "$15.48 restocking fee\n"
        "- 1 x Everyday Cotton T-Shirt, order 1047 (unopened): $20.00\n\n"
        "Choose Confirm to request it or Not now to leave it."
    )
    assert refunds(db, 1047) == []


def test_confirm_creates_one_refund_with_the_picked_items(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund")
    turn(selection=[pick(1042, BLENDER), pick(1047, SHIRT, quantity=2)])
    response = turn(confirm=True)
    assert response.reply.startswith(
        "The customer picked the items in the return form and confirmed the amount. "
        "A refund of $129.00 for orders 1042 and 1047 has been approved."
    )
    [refund] = refunds(db, 1047)
    assert sorted((i.order_id, i.product_id, i.quantity) for i in refund.items) == [
        (1042, BLENDER, 1),
        (1047, SHIRT, 2),
    ]


def test_not_now_on_the_form_changes_nothing(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042:1")
    response = turn(confirm=False)
    assert response.reply == (
        "The customer closed the return form without choosing any items. "
        "Nothing was changed."
    )
    assert refunds(db, 1042) == []


def test_not_now_on_the_summary_changes_nothing(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042:1")
    turn(selection=[pick(1042, BLENDER)])
    response = turn(confirm=False)
    assert "chose not to request the refund" in response.reply
    assert refunds(db, 1042) == []


def test_large_refund_shows_the_fee_and_goes_to_staff(stand_in_graph, db):
    turn = conversation(stand_in_graph, BEN)
    turn(message="refund 2001:2")
    response = turn(selection=[pick(2001, LAPTOP, condition="opened")])
    assert response.pending_action.refund.needs_review
    assert "$791.12 after a $107.88 restocking fee" in response.reply
    assert "approved by our support team" in response.reply
    response = turn(confirm=True)
    assert "No money has been refunded yet." in response.reply
    assert [r.status for r in refunds(db, 2001)] == ["pending_review"]


def test_an_item_that_was_not_offered_is_refused(stand_in_graph, db):
    """A crafted answer adding the old laptop (past its window) gets no summary."""
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund")
    response = turn(selection=[pick(1042, BLENDER), pick(1045, LAPTOP)])
    assert response.pending_action is None
    assert response.reply == "That item cannot be returned. Nothing was changed."
    assert refunds(db, 1042) == []


def test_more_than_is_left_is_refused_with_the_reason(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1047:5")
    response = turn(selection=[pick(1047, SHIRT, quantity=3)])
    assert response.pending_action is None
    assert "Only 2 x Everyday Cotton T-Shirt" in response.reply


def test_a_refunded_item_is_not_offered_again(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042:1")
    turn(selection=[pick(1042, BLENDER)])
    turn(confirm=True)
    response = turn(message="refund")
    assert (1042, BLENDER) not in {
        (i.order_id, i.product_id) for i in response.pending_action.items
    }


def test_the_form_only_ever_shows_the_customers_own_items(stand_in_graph, db):
    response = conversation(stand_in_graph, BEN)(message="refund 1042:1")
    offered = {(i.order_id, i.product_id) for i in response.pending_action.items}
    assert offered == {(2001, LAPTOP)}
    assert not any(i.suggested for i in response.pending_action.items)


def test_answers_must_fit_what_is_waiting(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    with pytest.raises(NothingToConfirm):
        turn(selection=[pick(1042, BLENDER)])
    turn(message="refund 1042:1")
    with pytest.raises(AnswerDoesNotFit):
        turn(confirm=True)  # the form needs items, not Confirm
    turn(selection=[pick(1042, BLENDER)])
    with pytest.raises(AnswerDoesNotFit):
        turn(selection=[pick(1042, BLENDER)])  # the summary needs Confirm
    assert refunds(db, 1042) == []


def test_typing_instead_of_answering_drops_the_return(stand_in_graph, db):
    turn = conversation(stand_in_graph, ASHA)
    turn(message="refund 1042:1")
    response = turn(message="actually, never mind")
    assert response.reply == "echo: actually, never mind"
    assert response.pending_action is None
    assert refunds(db, 1042) == []


def test_returnable_list_gives_reasons_for_the_rest(db):
    listing = json.loads(returnable_for_agent(db, ASHA))
    assert {(i["order_id"], i["item"]) for i in listing["returnable"]} == {
        (1042, "Whirl 500 Blender"),
        (1047, "Pulse Wireless Headphones"),
        (1047, "Everyday Cotton T-Shirt"),
    }
    headphones = next(i for i in listing["returnable"] if i["product_id"] == HEADPHONES)
    assert "opened_return_by" in headphones  # electronics: shorter when opened
    reasons = {i["order_id"]: i["reason"] for i in listing["not_returnable"]}
    assert "past the 21-day return window" in reasons[1045]
    assert "Only delivered orders" in reasons[1043]
    assert "cancelled instead" in reasons[1046]
