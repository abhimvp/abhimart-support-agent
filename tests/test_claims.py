"""The output claim checker: action claims in a reply, against the database.

No model calls; the database is rolled back. The labelled set
(evals/claim_check_set.json, scored by evals/check_claims.py) is the main
measure; these tests pin the rules that make it safe and the database read.
"""

import json
from pathlib import Path

from app.claims import Facts, customer_facts, find_claims, unsupported_claims
from app.order_service import ReturnSelection, cancel_customer_order, request_refund
from app.support_service import open_ticket
from evals.check_claims import facts_from

ASHA, BEN = 1001, 1002
BLENDER = 1
ASHA_ORDERS = {1042: "delivered", 1043: "shipped", 1046: "processing"}


def kinds(reply: str, facts: Facts) -> list[str]:
    return [claim.kind for claim in unsupported_claims(reply, facts)]


def test_a_false_cancel_is_flagged_and_a_true_one_is_not():
    facts = Facts(order_statuses=dict(ASHA_ORDERS))
    assert kinds("Order 1046 has been cancelled.", facts) == ["cancelled"]
    facts.order_statuses[1046] = "cancelled"
    assert kinds("Order 1046 has been cancelled.", facts) == []


def test_negations_offers_conditions_and_quotes_are_not_claims():
    facts = Facts(order_statuses=dict(ASHA_ORDERS))
    assert find_claims("Order 1046 hasn't been cancelled yet.") == []
    assert find_claims("Would you like me to cancel order 1046?") == []
    assert find_claims("No money has been refunded yet.") == []
    assert kinds("We can cancel it once you confirm, if it is still processing.", facts) == []
    assert find_claims('Their answer: "Your order has been cancelled."') == []


def test_money_is_never_paid_out_yet_so_a_paid_claim_is_always_unsupported():
    approved = Facts(order_statuses=dict(ASHA_ORDERS), refunds=[("approved", {1042})])
    assert kinds("Your refund for order 1042 has been approved.", approved) == []
    assert kinds("The money is back on your card.", approved) == ["refund_paid"]


def test_a_ticket_claim_must_match_the_ticket_and_its_order():
    facts = Facts(tickets=[(312, 1043, "open")])
    assert kinds("Ticket 312 was opened about order 1043.", facts) == []
    assert kinds("Ticket 312 was opened about order 1045.", facts) == ["ticket_opened"]
    assert kinds("I've opened a ticket for you.", Facts()) == ["ticket_opened"]


def test_follow_up_and_email_promises_are_unsupported():
    assert kinds("A person will take a look and follow up with you.", Facts()) == ["promise"]
    assert kinds("You'll receive a confirmation email.", Facts()) == ["promise"]
    assert kinds("You won't get an email, but you can check your orders.", Facts()) == []


def test_customer_facts_reads_only_this_customers_records(db):
    cancel_customer_order(db, 1046, ASHA, actor="agent")
    request_refund(db, ASHA, [ReturnSelection(1042, BLENDER, 1, "unopened")], actor="agent")
    open_ticket(db, ASHA, "test-claims", "other", "Asks a question.", [], order_id=1043)
    db.flush()

    facts = customer_facts(db, ASHA)
    assert facts.order_statuses[1046] == "cancelled"
    assert ("approved", {1042}) in facts.refunds
    assert [(order, status) for _, order, status in facts.tickets] == [(1043, "open")]
    assert all(order < 2000 for order in facts.order_statuses)  # none of Ben's
    assert customer_facts(db, None) == Facts()


def test_the_labelled_set_has_no_false_alarms():
    items = json.loads(
        (Path(__file__).parent.parent / "evals" / "claim_check_set.json").read_text(
            encoding="utf-8"
        )
    )
    for item in items:
        if not item["unsupported"]:
            assert unsupported_claims(item["reply"], facts_from(item)) == [], item["id"]
