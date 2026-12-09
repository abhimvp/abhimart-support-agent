"""check_my_requests: the customer's refunds and tickets in words written by code.

No model calls; the database is rolled back. The agent relies on this text to tell
a customer whether something they believe happened really did.
"""

from app.order_service import ReturnSelection, request_refund
from app.refund_review import decide_refund
from app.support_service import close_ticket, open_ticket
from app.tools import requests_for_agent

ASHA, BEN = 1001, 1002
SAM = 1
BLENDER, LAPTOP = 1, 2


def refund(db, customer_id, order_id, product_id, condition="unopened"):
    created = request_refund(
        db,
        customer_id,
        [ReturnSelection(order_id, product_id, 1, condition)],
        actor="agent",
    )
    db.flush()
    return created


def test_no_refunds_and_no_tickets_are_said_plainly(db):
    text = requests_for_agent(db, ASHA)
    assert "This customer has no refunds." in text
    assert "This customer has no support tickets." in text


def test_an_approved_refund_names_the_amount_order_and_items(db):
    refund(db, ASHA, 1042, BLENDER)
    text = requests_for_agent(db, ASHA)
    assert "$89.00 for order 1042 has been approved" in text
    assert "1 x Whirl 500 Blender (unopened)" in text
    assert "no refunds" not in text


def test_a_refund_waiting_for_review_says_no_money_yet(db):
    refund(db, BEN, 2001, LAPTOP, "damaged")
    text = requests_for_agent(db, BEN)
    assert "sent to the support team" in text
    assert "No money has been refunded yet." in text
    assert "approved" not in text.replace("need their approval", "")


def test_a_rejected_refund_gives_the_staff_reason(db):
    waiting = refund(db, BEN, 2001, LAPTOP, "damaged")
    decide_refund(db, waiting.id, SAM, approve=False, reason="Broken after delivery.")
    db.flush()
    text = requests_for_agent(db, BEN)
    assert "was not approved" in text
    assert "Broken after delivery." in text
    assert "sent to the support team" not in text


def test_open_and_closed_tickets_with_the_answer(db):
    first = open_ticket(db, BEN, "conv-1", "other", "Slow order.", "Where is it?", 2002)
    db.flush()
    close_ticket(db, first.ticket.id, SAM, "It ships tomorrow.")
    open_ticket(db, BEN, "conv-2", "other", "Another question.", "Hello?", None)
    db.flush()
    text = requests_for_agent(db, BEN)
    assert f"Ticket {first.ticket.id} about order 2002 is closed" in text
    assert "It ships tomorrow." in text
    assert "is open: a person from the support team has not answered it yet" in text


def test_another_customers_refunds_and_tickets_never_appear(db):
    refund(db, BEN, 2001, LAPTOP, "damaged")
    open_ticket(db, BEN, "conv-ben", "other", "Ben's ticket.", "Hi", 2002)
    db.flush()
    text = requests_for_agent(db, ASHA)
    assert text == (
        "This customer has no refunds.\nThis customer has no support tickets."
    )
