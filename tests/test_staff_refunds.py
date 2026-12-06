"""Staff review of refunds over the limit: who may decide, deciding once, the
action log, and what the customer sees afterwards."""

import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import OrderEvent, Refund
from app.order_service import ReturnSelection, request_refund, returnable_items
from app.refund_review import RefundAlreadyDecided, decide_refund
from app.seed import seed

ASHA, BEN = 1001, 1002
SAM = 1  # the seeded staff member
BEN_LAPTOP, LAPTOP_ID = 2001, 2
BLENDER, BLENDER_ID = 1042, 1


def ben_opened_laptop(db) -> Refund:
    """Ben's opened laptop: $791.12 after the fee, over the limit, so it waits."""
    refund = request_refund(
        db, BEN, [ReturnSelection(BEN_LAPTOP, LAPTOP_ID, 1, "opened")], "agent"
    )
    assert refund.status == "pending_review"
    return refund


def staff_events(db, order_id):
    return [
        (e.action, e.actor, e.staff_id)
        for e in db.scalars(
            select(OrderEvent)
            .where(OrderEvent.order_id == order_id)
            .order_by(OrderEvent.id)
        )
    ]


# Logins and roles


@pytest.mark.parametrize(
    "path, email, password",
    [
        # Each login looks only in its own table.
        ("/staff/login", "asha@example.com", "asha-dev-pass"),
        ("/auth/login", "sam@staff.example.com", "sam-staff-pass"),
        ("/staff/login", "sam@staff.example.com", "wrong-password"),
    ],
)
def test_logins_do_not_cross(client, path, email, password):
    response = client.post(path, data={"username": email, "password": password})
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/orders"),
        ("get", "/orders/1043"),
        ("post", "/orders/1046/cancel"),
        ("get", "/refunds"),
        ("get", "/auth/me"),
        ("post", "/chat"),
        ("post", "/chat/stream"),
    ],
)
def test_staff_token_is_refused_on_customer_routes(client, sam, method, path):
    response = client.request(method, path, headers=sam, json={"message": "hi"})
    assert response.status_code == 403
    assert response.json()["detail"] == "This needs a customer account"


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/staff/me"),
        ("get", "/staff/refunds"),
        ("get", "/staff/refunds/1"),
        ("post", "/staff/refunds/1/approve"),
        ("post", "/staff/refunds/1/reject"),
    ],
)
def test_customer_token_is_refused_on_staff_routes(client, asha, method, path):
    response = client.request(method, path, headers=asha, json={"reason": "no"})
    assert response.status_code == 403
    assert response.json()["detail"] == "This needs a staff account"


@pytest.mark.parametrize("path", ["/staff/refunds", "/staff/me"])
def test_staff_routes_need_a_token(client, path):
    assert client.get(path).status_code == 401


def token(payload: dict) -> dict[str, str]:
    payload = {"exp": datetime.now(timezone.utc) + timedelta(minutes=5), **payload}
    encoded = jwt.encode(payload, settings.jwt_secret.get_secret_value(), "HS256")
    return {"Authorization": f"Bearer {encoded}"}


def test_a_staff_id_is_never_read_as_a_customer_id(client):
    # Even a staff token whose id matches a customer's cannot read that customer's data.
    response = client.get("/orders", headers=token({"sub": "1001", "role": "staff"}))
    assert response.status_code == 403


def test_tokens_from_before_roles_still_work_for_customers(client):
    response = client.get("/orders", headers=token({"sub": "1001"}))
    assert response.status_code == 200


def test_a_token_with_an_unknown_role_is_invalid(client):
    response = client.get("/orders", headers=token({"sub": "1001", "role": "admin"}))
    assert response.status_code == 401


def test_staff_me(client, sam):
    assert client.get("/staff/me", headers=sam).json()["name"] == "Sam Lee"


# The queue and one refund


def test_queue_lists_refunds_waiting_for_review(client, sam, db):
    refund = ben_opened_laptop(db)
    request_refund(db, ASHA, [ReturnSelection(BLENDER, BLENDER_ID, 1, "unopened")], "agent")
    queue = client.get("/staff/refunds", headers=sam).json()
    assert [r["id"] for r in queue] == [refund.id]  # the approved blender is not in it
    [waiting] = queue
    assert waiting["customer"]["name"] == "Ben Carter"
    assert Decimal(waiting["amount"]) == Decimal("791.12")
    assert waiting["items"][0]["product_name"] == "Nimbus 14 Laptop"
    assert waiting["items"][0]["condition"] == "opened"
    assert waiting["decider"] is None
    approved = client.get("/staff/refunds?status=approved", headers=sam).json()
    assert [r["customer"]["name"] for r in approved] == ["Asha Rao"]


def test_queue_refuses_an_unknown_status(client, sam):
    assert client.get("/staff/refunds?status=lost", headers=sam).status_code == 422


def test_one_refund_comes_with_its_order_history_and_other_refunds(client, sam, db):
    refund = ben_opened_laptop(db)
    review = client.get(f"/staff/refunds/{refund.id}", headers=sam).json()
    assert review["refund"]["id"] == refund.id
    assert [(e["order_id"], e["action"]) for e in review["events"]] == [
        (BEN_LAPTOP, "refund_requested")
    ]
    assert review["other_refunds"] == []


def test_unknown_refund_is_404(client, sam):
    for path in ("/staff/refunds/999999", "/staff/refunds/999999/approve"):
        assert client.request(
            "get" if path.endswith("999999") else "post", path, headers=sam
        ).status_code == 404


# Deciding


def test_staff_approve_a_refund(client, sam, ben, db):
    refund = ben_opened_laptop(db)
    response = client.post(f"/staff/refunds/{refund.id}/approve", headers=sam)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["decider"]["name"] == "Sam Lee"
    assert body["decided_at"] is not None
    assert staff_events(db, BEN_LAPTOP) == [
        ("refund_requested", "agent", None),
        ("refund_approved", "staff", SAM),
    ]
    # The customer sees the decision, but not which staff member made it.
    [mine] = client.get("/refunds", headers=ben).json()
    assert (mine["id"], mine["status"]) == (refund.id, "approved")
    assert "decider" not in mine and "customer" not in mine


def test_staff_reject_a_refund_with_a_reason(client, sam, ben, db):
    refund = ben_opened_laptop(db)
    response = client.post(
        f"/staff/refunds/{refund.id}/reject",
        headers=sam,
        json={"reason": "  The laptop was returned with a cracked screen.  "},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    [mine] = client.get("/refunds", headers=ben).json()
    assert mine["decision_reason"] == "The laptop was returned with a cracked screen."
    assert staff_events(db, BEN_LAPTOP)[-1] == ("refund_rejected", "staff", SAM)


def test_a_rejected_item_can_be_asked_for_again(db):
    # A rejection frees the item: the customer may ask again (for example with
    # photos), and staff decide again.
    refund = ben_opened_laptop(db)
    decide_refund(db, refund.id, SAM, approve=False, reason="Needs photos.")
    returnable, _ = returnable_items(db, BEN)
    assert [(i.order_id, i.quantity_left) for i in returnable] == [(BEN_LAPTOP, 1)]


@pytest.mark.parametrize("body", [{}, {"reason": ""}, {"reason": "   "}, {"reason": "x" * 501}])
def test_reject_needs_a_reason(client, sam, db, body):
    refund = ben_opened_laptop(db)
    response = client.post(f"/staff/refunds/{refund.id}/reject", headers=sam, json=body)
    assert response.status_code == 422
    assert db.get(Refund, refund.id).status == "pending_review"


def test_a_refund_is_decided_only_once(client, sam, db):
    refund = ben_opened_laptop(db)
    assert client.post(f"/staff/refunds/{refund.id}/approve", headers=sam).status_code == 200
    again = client.post(f"/staff/refunds/{refund.id}/approve", headers=sam)
    flipped = client.post(
        f"/staff/refunds/{refund.id}/reject", headers=sam, json={"reason": "Changed my mind"}
    )
    assert again.status_code == flipped.status_code == 409
    assert again.json()["detail"] == "refund is already approved"
    assert db.get(Refund, refund.id).status == "approved"
    assert len(staff_events(db, BEN_LAPTOP)) == 2  # requested, approved once


def test_refunds_approved_by_the_rules_cannot_be_decided(client, sam, db):
    refund = request_refund(
        db, ASHA, [ReturnSelection(BLENDER, BLENDER_ID, 1, "unopened")], "agent"
    )
    response = client.post(f"/staff/refunds/{refund.id}/approve", headers=sam)
    assert response.status_code == 409


def test_service_refuses_a_rejection_without_a_reason(db):
    refund = ben_opened_laptop(db)
    with pytest.raises(ValueError):
        decide_refund(db, refund.id, SAM, approve=False, reason=None)


def test_database_refuses_a_rejection_without_a_reason(db):
    refund = ben_opened_laptop(db)
    refund.status, refund.decided_at, refund.decided_by = "rejected", datetime.now(timezone.utc), SAM
    with pytest.raises(IntegrityError):
        db.flush()


def test_database_refuses_a_staff_event_without_the_staff_member(db):
    db.add(
        OrderEvent(order_id=BEN_LAPTOP, customer_id=BEN, action="refund_approved", actor="staff")
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_customers_see_only_their_own_refunds(client, asha, ben, db):
    ben_opened_laptop(db)
    assert client.get("/refunds", headers=asha).json() == []
    assert len(client.get("/refunds", headers=ben).json()) == 1


# Two staff members deciding at the same moment


def test_two_staff_deciding_at_once_decide_it_once():
    """Needs committed data and two real connections, so it does not use the
    rolled-back db fixture, and puts the seed back afterwards."""
    with SessionLocal.begin() as setup:
        refund_id = ben_opened_laptop(setup).id
    first = SessionLocal()
    second_result: list = []

    def second_staff() -> None:
        with SessionLocal() as second:
            try:
                decide_refund(second, refund_id, SAM, approve=False, reason="Too late.")
                second.commit()
                second_result.append("decided")
            except RefundAlreadyDecided as error:
                second_result.append(error.status)

    try:
        decide_refund(first, refund_id, SAM, approve=True)  # holds the row lock
        thread = threading.Thread(target=second_staff)
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive()  # waiting for the first decision's lock
        first.commit()
        thread.join(timeout=10)
        assert second_result == ["approved"]  # it saw the first decision and stopped
        with Session(first.get_bind()) as check:
            assert check.get(Refund, refund_id).status == "approved"
    finally:
        first.close()
        with SessionLocal.begin() as cleanup:
            seed(cleanup)
