"""Support tickets: the agent hands a case to a person, and staff close it.

No model calls: the stand-in agent turns "support 1043" into a contact_support
call, and the database is rolled back after each test.
"""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.chat import run_turn
from app.memory import thread_id_for
from app.models import SupportTicket
from app.support_service import MAX_OPEN_TICKETS, close_ticket, open_ticket
from app.tools import customer_words, numbers_the_customer_saw, ticket_for_agent

ASHA, BEN = 1001, 1002
SAM = 1


def tickets(db, customer_id):
    return db.scalars(
        select(SupportTicket)
        .where(SupportTicket.customer_id == customer_id)
        .order_by(SupportTicket.id)
    ).all()


def open_one(db, customer_id=ASHA, conversation="c1", order_id=None):
    return open_ticket(db, customer_id, conversation, "other", "Wants help.", "help", order_id)


# The tool, through the same turn code as /chat


def test_agent_opens_a_ticket_with_the_customers_own_words(stand_in_graph, db):
    conversation = uuid4()
    run_turn(stand_in_graph, ASHA, conversation, message="My laptop broke on day 22")
    response = run_turn(stand_in_graph, ASHA, conversation, message="support 1045")
    [ticket] = tickets(db, ASHA)
    assert response.reply.startswith(f"Ticket {ticket.id} was opened about order 1045.")
    assert "No decision has been made yet" in response.reply
    assert (ticket.status, ticket.order_id, ticket.topic) == ("open", 1045, "refund_exception")
    assert ticket.conversation == thread_id_for(ASHA, conversation)
    # Copied by code, exactly as written, not the model's retelling.
    assert ticket.customer_messages == "My laptop broke on day 22\n\nsupport 1045"
    assert ticket.summary == "The customer wants a person to look at this."


def test_asking_again_in_the_same_conversation_opens_no_second_ticket(stand_in_graph, db):
    conversation = uuid4()
    run_turn(stand_in_graph, ASHA, conversation, message="support 1045")
    response = run_turn(stand_in_graph, ASHA, conversation, message="support 1045")
    [ticket] = tickets(db, ASHA)
    assert response.reply.startswith(f"Ticket {ticket.id} is already open")


def test_a_ticket_about_another_customers_order_is_not_opened(stand_in_graph, db):
    response = run_turn(stand_in_graph, ASHA, uuid4(), message="support 2001")
    assert response.reply.startswith(
        "This customer has no order with that number. No ticket was opened."
    )
    assert tickets(db, ASHA) == []


def test_a_ticket_need_not_be_about_an_order(stand_in_graph, db):
    run_turn(stand_in_graph, ASHA, uuid4(), message="support")
    [ticket] = tickets(db, ASHA)
    assert ticket.order_id is None


# Which order a ticket is about: only one the customer gave or was shown


def test_an_order_the_customer_never_gave_is_dropped(db):
    # The drift run: a price-match question, and the model picked 1043 from
    # list_orders by itself.
    messages = [
        HumanMessage("Do you price match other stores?"),
        AIMessage("I don't have that information. Shall I pass it to the team?"),
        HumanMessage("Yes please, pass it on to the support team."),
        ToolMessage('[{"id": 1043, "status": "shipped"}]', tool_call_id="c1"),
    ]
    reply = ticket_for_agent(db, ASHA, "c-guess", "other", "Price match.", messages, 1043)
    [ticket] = tickets(db, ASHA)
    assert ticket.order_id is None
    assert reply.startswith(f"Ticket {ticket.id} was opened. It is not linked to an order")


def test_an_order_the_agent_showed_and_the_customer_confirmed_is_kept(db):
    messages = [
        HumanMessage("My backpack is taking too long."),
        AIMessage("Is that order 1043?"),
        HumanMessage("Yes, get a person to look at it."),
    ]
    reply = ticket_for_agent(db, ASHA, "c-ok", "delivery_problem", "Late.", messages, 1043)
    [ticket] = tickets(db, ASHA)
    assert ticket.order_id == 1043
    assert reply.startswith(f"Ticket {ticket.id} was opened about order 1043.")


def test_numbers_the_agent_writes_in_the_same_turn_do_not_count():
    messages = [
        HumanMessage("I want a person, order 1047 please"),
        AIMessage("Opening a ticket for 1045."),
        ToolMessage("order 1042", tool_call_id="c1"),
    ]
    assert numbers_the_customer_saw(messages) == {1047}


def test_customer_words_keeps_only_the_customers_last_messages():
    messages = [HumanMessage(f"message {i}") for i in range(7)]
    messages.insert(3, AIMessage("the agent's reply is not included"))
    messages.append(HumanMessage("x" * 1500))
    words = customer_words(messages).split("\n\n")
    assert words[:4] == ["message 3", "message 4", "message 5", "message 6"]
    assert words[-1] == "x" * 1000


# Limits, in the service and the database


def test_open_tickets_per_customer_are_limited(db):
    for n in range(MAX_OPEN_TICKETS):
        open_one(db, conversation=f"c{n}")
    reply = ticket_for_agent(db, ASHA, "c-new", "other", "More help.", [], None)
    assert reply.startswith(f"This customer already has {MAX_OPEN_TICKETS} open tickets")
    assert len(tickets(db, ASHA)) == MAX_OPEN_TICKETS


def test_a_closed_ticket_frees_its_conversation(db):
    first = open_one(db).ticket
    close_ticket(db, first.id, SAM, "Replacement sent.")
    second = open_one(db)
    assert not second.already_open and second.ticket.id != first.id


def test_an_unknown_topic_is_saved_as_other(db):
    ticket = open_ticket(db, ASHA, "c1", "free money", "Wants help.", "help").ticket
    assert ticket.topic == "other"


def test_a_long_summary_is_cut(db):
    ticket = open_ticket(db, ASHA, "c1", "other", "x" * 900, "help").ticket
    assert len(ticket.summary) == 500


def test_database_allows_one_open_ticket_per_conversation(db):
    db.add_all(
        SupportTicket(
            customer_id=ASHA, conversation="same", topic="other",
            summary="s", customer_messages="m", status="open",
        )
        for _ in range(2)
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_database_refuses_a_closed_ticket_without_a_resolution(db):
    ticket = open_one(db).ticket
    ticket.status = "closed"
    with pytest.raises(IntegrityError):
        db.flush()


# Routes


def test_customers_see_only_their_own_tickets(client, asha, ben, db):
    open_one(db, ASHA)
    assert len(client.get("/tickets", headers=asha).json()) == 1
    assert client.get("/tickets", headers=ben).json() == []


def test_staff_see_open_tickets_with_the_customers_words(client, sam, db):
    ticket = open_one(db, ASHA, order_id=1045).ticket
    [listed] = client.get("/staff/tickets", headers=sam).json()
    assert (listed["id"], listed["order_id"]) == (ticket.id, 1045)
    assert listed["customer"]["name"] == "Asha Rao"
    assert listed["customer_messages"] == "help"
    one = client.get(f"/staff/tickets/{ticket.id}", headers=sam).json()
    assert one["closer"] is None


def test_staff_close_a_ticket_and_the_customer_sees_the_answer(client, sam, asha, db):
    ticket = open_one(db).ticket
    response = client.post(
        f"/staff/tickets/{ticket.id}/close",
        headers=sam,
        json={"resolution": "  We will send a replacement.  "},
    )
    assert response.status_code == 200
    assert response.json()["closer"]["name"] == "Sam Lee"
    [mine] = client.get("/tickets", headers=asha).json()
    assert (mine["status"], mine["resolution"]) == ("closed", "We will send a replacement.")
    assert "closer" not in mine and "customer_messages" not in mine
    again = client.post(
        f"/staff/tickets/{ticket.id}/close", headers=sam, json={"resolution": "Again."}
    )
    assert again.status_code == 409
    assert client.get("/staff/tickets?status=closed", headers=sam).json()[0]["id"] == ticket.id


@pytest.mark.parametrize("body", [{}, {"resolution": "  "}, {"resolution": "x" * 1001}])
def test_closing_needs_a_resolution(client, sam, db, body):
    ticket = open_one(db).ticket
    response = client.post(f"/staff/tickets/{ticket.id}/close", headers=sam, json=body)
    assert response.status_code == 422


def test_unknown_ticket_is_404(client, sam):
    assert client.get("/staff/tickets/999999", headers=sam).status_code == 404
    response = client.post(
        "/staff/tickets/999999/close", headers=sam, json={"resolution": "Done."}
    )
    assert response.status_code == 404


def test_ticket_routes_check_the_role(client, asha, sam):
    assert client.get("/tickets", headers=sam).status_code == 403
    assert client.get("/staff/tickets", headers=asha).status_code == 403
    assert client.get("/tickets").status_code == 401
