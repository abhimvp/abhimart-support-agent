import pytest
from sqlalchemy import select

from app.models import Order, OrderEvent

BAD_TOKEN = {"Authorization": "Bearer not.a.real.token"}


@pytest.mark.parametrize(
    "email, password",
    [
        ("asha@example.com", "wrong-password"),
        ("nobody@example.com", "anything"),
    ],
)
def test_bad_login_gets_the_same_401(client, email, password):
    response = client.post(
        "/auth/login", data={"username": email, "password": password}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


def test_customer_can_read_own_order(client, asha, ben):
    assert client.get("/orders/1043", headers=asha).status_code == 200
    assert client.get("/orders/2001", headers=ben).status_code == 200


def test_customer_cannot_read_another_customers_order(client, asha, ben):
    assert client.get("/orders/2001", headers=asha).status_code == 404
    assert client.get("/orders/1043", headers=ben).status_code == 404


def test_customer_lists_only_own_orders(client, asha, ben):
    asha_orders = client.get("/orders", headers=asha).json()
    ben_orders = client.get("/orders", headers=ben).json()
    assert sorted(order["id"] for order in asha_orders) == [1042, 1043, 1045, 1046, 1047]
    assert sorted(order["id"] for order in ben_orders) == [2001, 2002]


def test_orders_are_listed_newest_first(client, asha):
    placed = [
        order["placed_at"] for order in client.get("/orders", headers=asha).json()
    ]
    assert placed == sorted(placed, reverse=True)


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/orders/1043"),
        ("get", "/orders"),
        ("get", "/auth/me"),
        ("post", "/chat"),
        ("post", "/chat/stream"),
        ("post", "/orders/1046/cancel"),
        ("get", "/refunds"),
    ],
)
@pytest.mark.parametrize("headers", [{}, BAD_TOKEN])
def test_requests_without_a_valid_token_are_rejected(client, method, path, headers):
    response = client.request(method, path, headers=headers, json={"message": "hi"})
    assert response.status_code == 401


def cancel_events(db, order_id):
    return db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id)).all()


def test_customer_can_cancel_own_processing_order(client, asha, db):
    response = client.post("/orders/1046/cancel", headers=asha)
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    [event] = cancel_events(db, 1046)
    assert (event.action, event.actor) == ("cancelled", "api")


def test_repeating_a_cancel_is_safe(client, asha, db):
    first = client.post("/orders/1046/cancel", headers=asha)
    second = client.post("/orders/1046/cancel", headers=asha)
    assert first.status_code == second.status_code == 200
    assert second.json()["status"] == "cancelled"
    assert len(cancel_events(db, 1046)) == 1


def test_shipped_order_cannot_be_cancelled(client, asha, db):
    response = client.post("/orders/1043/cancel", headers=asha)
    assert response.status_code == 409
    assert (
        response.json()["detail"] == "order is shipped and can no longer be cancelled"
    )
    assert db.get(Order, 1043).status == "shipped"


def test_customer_cannot_cancel_another_customers_order(client, asha, db):
    assert client.post("/orders/2002/cancel", headers=asha).status_code == 404
    assert db.get(Order, 2002).status == "processing"
    assert cancel_events(db, 2002) == []


def test_chat_rejects_a_conversation_id_that_is_not_a_uuid(client, asha):
    response = client.post(
        "/chat", headers=asha, json={"message": "hi", "conversation_id": "1001"}
    )
    assert response.status_code == 422


CONVERSATION = "1c7a3b0e-1111-4c4c-9d9d-000000000001"
SHIRT = {"order_id": 1047, "product_id": 5, "quantity": 1, "condition": "unopened"}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {
            "message": "hi",
            "confirm": True,
            "conversation_id": "1c7a3b0e-1111-4c4c-9d9d-000000000001",
        },
        {"confirm": True},
        {"selection": [SHIRT]},
        {"selection": [SHIRT], "confirm": True, "conversation_id": CONVERSATION},
        {"selection": [], "conversation_id": CONVERSATION},
        {"selection": [{**SHIRT, "quantity": 0}], "conversation_id": CONVERSATION},
        {"selection": [{**SHIRT, "condition": "like new"}], "conversation_id": CONVERSATION},
    ],
)
def test_chat_needs_a_message_or_an_answer_with_its_conversation(client, asha, body):
    assert client.post("/chat", headers=asha, json=body).status_code == 422
