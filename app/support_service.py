"""Support tickets: cases the agent hands to a person, and staff closing them.

Opening a ticket changes no order and moves no money, so the agent opens one
without a Confirm button. Code still sets the limits: the order must be the
customer's, one open ticket per conversation, and a few open per customer.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import SupportTicket
from app.order_service import get_customer_order

MAX_OPEN_TICKETS = 3
SUMMARY_LIMIT = 500
TOPICS = ("refund_exception", "damaged_item", "delivery_problem", "other")

TICKET_LOAD = (selectinload(SupportTicket.customer), selectinload(SupportTicket.closer))


class TicketNotFound(Exception):
    pass


class TooManyOpenTickets(Exception):
    pass


class TicketAlreadyClosed(Exception):
    pass


@dataclass
class TicketResult:
    ticket: SupportTicket
    already_open: bool  # this conversation already had an open ticket


def open_ticket_for(session: Session, conversation: str) -> SupportTicket | None:
    return session.scalar(
        select(SupportTicket).where(
            SupportTicket.conversation == conversation, SupportTicket.status == "open"
        )
    )


def open_ticket(
    session: Session,
    customer_id: int,
    conversation: str,
    topic: str,
    summary: str,
    customer_messages: str,
    order_id: int | None = None,
) -> TicketResult:
    """Open a ticket, or return the one already open for this conversation.

    Raises OrderNotFound for an order that is not the customer's, and
    TooManyOpenTickets past the limit. The caller commits.
    """
    if topic not in TOPICS:
        topic = "other"
    if order_id is not None:
        get_customer_order(session, order_id, customer_id)  # only their own orders
    existing = open_ticket_for(session, conversation)
    if existing is not None:
        return TicketResult(existing, already_open=True)
    open_count = session.scalar(
        select(func.count())
        .select_from(SupportTicket)
        .where(SupportTicket.customer_id == customer_id, SupportTicket.status == "open")
    )
    if open_count >= MAX_OPEN_TICKETS:
        raise TooManyOpenTickets(customer_id)
    ticket = SupportTicket(
        customer_id=customer_id,
        conversation=conversation,
        order_id=order_id,
        topic=topic,
        summary=summary.strip()[:SUMMARY_LIMIT],
        customer_messages=customer_messages,
        status="open",
    )
    # The partial unique index allows one open ticket per conversation. If a
    # second request got here at the same moment, its insert fails and it
    # returns the ticket the first one opened.
    try:
        with session.begin_nested():
            session.add(ticket)
    except IntegrityError:
        return TicketResult(open_ticket_for(session, conversation), already_open=True)
    return TicketResult(ticket, already_open=False)


def list_tickets(session: Session, status: str, limit: int = 50) -> list[SupportTicket]:
    """Tickets with this status, oldest first."""
    return list(
        session.scalars(
            select(SupportTicket)
            .where(SupportTicket.status == status)
            .order_by(SupportTicket.created_at, SupportTicket.id)
            .limit(limit)
            .options(*TICKET_LOAD)
        )
    )


def get_ticket(session: Session, ticket_id: int) -> SupportTicket:
    ticket = session.scalar(
        select(SupportTicket).where(SupportTicket.id == ticket_id).options(*TICKET_LOAD)
    )
    if ticket is None:
        raise TicketNotFound(ticket_id)
    return ticket


def close_ticket(
    session: Session, ticket_id: int, staff_id: int, resolution: str
) -> SupportTicket:
    """Close an open ticket with what the customer is told. Locked first, so it is
    closed once. The caller commits."""
    ticket = session.scalar(
        select(SupportTicket).where(SupportTicket.id == ticket_id).with_for_update()
    )
    if ticket is None:
        raise TicketNotFound(ticket_id)
    if ticket.status != "open":
        raise TicketAlreadyClosed(ticket_id)
    if not resolution:
        raise ValueError("Closing a ticket needs a resolution for the customer.")
    ticket.status = "closed"
    ticket.closed_at = datetime.now(timezone.utc)
    ticket.closed_by = staff_id
    ticket.resolution = resolution
    session.flush()
    session.expire(ticket)
    return get_ticket(session, ticket_id)


def list_customer_tickets(session: Session, customer_id: int) -> list[SupportTicket]:
    """The customer's own tickets, newest first."""
    return list(
        session.scalars(
            select(SupportTicket)
            .where(SupportTicket.customer_id == customer_id)
            .order_by(SupportTicket.created_at.desc(), SupportTicket.id.desc())
            .options(*TICKET_LOAD)
        )
    )
