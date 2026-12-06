"""Staff review of refunds over the limit, and refunds as the customer sees them.

The agent never calls these: a refund that needs review is decided by a person,
through authenticated staff routes. Code still enforces who may decide, that a
refund is decided only once, and that every decision is logged.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import OrderEvent, OrderItem, Refund, RefundItem

REFUND_LOAD = (
    selectinload(Refund.items)
    .selectinload(RefundItem.order_item)
    .selectinload(OrderItem.product),
    selectinload(Refund.customer),
    selectinload(Refund.decider),
)


class RefundNotFound(Exception):
    pass


class RefundAlreadyDecided(Exception):
    def __init__(self, refund_id: int, status: str) -> None:
        super().__init__(f"Refund {refund_id} is already {status}.")
        self.status = status


@dataclass
class RefundReview:
    """What a staff member needs to decide: the refund, the history of the orders
    it covers, and the customer's other refunds."""

    refund: Refund
    events: list[OrderEvent]
    other_refunds: list[Refund]


def list_refunds(session: Session, status: str, limit: int = 50) -> list[Refund]:
    """Refunds with this status, oldest first, so the longest waiting come first."""
    return list(
        session.scalars(
            select(Refund)
            .where(Refund.status == status)
            .order_by(Refund.created_at, Refund.id)
            .limit(limit)
            .options(*REFUND_LOAD)
        )
    )


def get_refund_review(session: Session, refund_id: int) -> RefundReview:
    refund = session.scalar(
        select(Refund).where(Refund.id == refund_id).options(*REFUND_LOAD)
    )
    if refund is None:
        raise RefundNotFound(refund_id)
    order_ids = sorted({item.order_id for item in refund.items})
    events = list(
        session.scalars(
            select(OrderEvent)
            .where(OrderEvent.order_id.in_(order_ids))
            .order_by(OrderEvent.created_at, OrderEvent.id)
        )
    )
    other_refunds = list(
        session.scalars(
            select(Refund)
            .where(Refund.customer_id == refund.customer_id, Refund.id != refund.id)
            .order_by(Refund.created_at.desc(), Refund.id.desc())
            .options(*REFUND_LOAD)
        )
    )
    return RefundReview(refund, events, other_refunds)


def decide_refund(
    session: Session,
    refund_id: int,
    staff_id: int,
    approve: bool,
    reason: str | None = None,
) -> Refund:
    """Approve or reject a refund that is waiting for review.

    The caller commits, so the decision and its events are saved together. The
    refund row is locked first, so when two staff members decide at once, the
    second waits, then finds it decided and is refused: a refund is decided once.
    """
    refund = session.scalar(
        select(Refund).where(Refund.id == refund_id).with_for_update()
    )
    if refund is None:
        raise RefundNotFound(refund_id)
    if refund.status != "pending_review":
        raise RefundAlreadyDecided(refund_id, refund.status)
    if not approve and not reason:
        # The routes require a reason too; this keeps the rule in one place for
        # every caller, and the database refuses a rejection without one as well.
        raise ValueError("A rejection needs a reason for the customer.")
    refund.status = "approved" if approve else "rejected"
    refund.decided_at = datetime.now(timezone.utc)
    refund.decided_by = staff_id
    refund.decision_reason = reason
    order_ids = sorted(
        set(
            session.scalars(
                select(RefundItem.order_id).where(RefundItem.refund_id == refund_id)
            )
        )
    )
    for order_id in order_ids:
        session.add(
            OrderEvent(
                order_id=order_id,
                customer_id=refund.customer_id,
                action="refund_approved" if approve else "refund_rejected",
                actor="staff",
                staff_id=staff_id,
            )
        )
    session.flush()
    # Loaded again with its items, so the caller can show what was decided.
    session.expire(refund)
    return session.scalar(
        select(Refund).where(Refund.id == refund_id).options(*REFUND_LOAD)
    )


def list_customer_refunds(session: Session, customer_id: int) -> list[Refund]:
    """The customer's own refunds, newest first, with each decision. Only ever
    this customer's."""
    return list(
        session.scalars(
            select(Refund)
            .where(Refund.customer_id == customer_id)
            .order_by(Refund.created_at.desc(), Refund.id.desc())
            .options(*REFUND_LOAD)
        )
    )
