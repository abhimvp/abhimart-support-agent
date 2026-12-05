from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Order, OrderEvent, OrderItem

# Only orders that have not shipped can be cancelled. Shipped orders are returned instead.
CANCELLABLE_STATUSES = {"processing"}


class OrderNotFound(Exception):
    pass


class OrderNotCancellable(Exception):
    def __init__(self, order_id: int, status: str) -> None:
        super().__init__(f"Order {order_id} is {status} and cannot be cancelled.")
        self.status = status


@dataclass
class CancelResult:
    order: Order
    already_cancelled: bool


def get_customer_order(session: Session, order_id: int, customer_id: int) -> Order:
    order = session.scalar(
        select(Order)
        .where(Order.id == order_id, Order.customer_id == customer_id)
        .options(selectinload(Order.items).selectinload(OrderItem.product))
    )
    if order is None:
        raise OrderNotFound(order_id)
    return order


def list_customer_orders(
    session: Session, customer_id: int, limit: int = 20
) -> list[Order]:
    """The customer's most recent orders, newest first. Only ever this customer's."""
    return list(
        session.scalars(
            select(Order)
            .where(Order.customer_id == customer_id)
            .order_by(Order.placed_at.desc())
            .limit(limit)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
    )


def cancel_customer_order(
    session: Session, order_id: int, customer_id: int, actor: str
) -> CancelResult:
    """Cancel one of the customer's orders if it has not shipped.

    The caller commits, so the status change and its event are saved together or
    not at all. Cancelling an order that is already cancelled succeeds without
    changing anything or logging again, so a retried request is safe.
    """
    # FOR UPDATE locks the row until commit, so two requests cannot both pass
    # the status check, and the order cannot ship between the check and the update.
    order = session.scalar(
        select(Order)
        .where(Order.id == order_id, Order.customer_id == customer_id)
        .with_for_update()
    )
    if order is None:
        raise OrderNotFound(order_id)
    if order.status == "cancelled":
        return CancelResult(order, already_cancelled=True)
    if order.status not in CANCELLABLE_STATUSES:
        raise OrderNotCancellable(order_id, order.status)
    order.status = "cancelled"
    session.add(
        OrderEvent(
            order_id=order.id, customer_id=customer_id, action="cancelled", actor=actor
        )
    )
    return CancelResult(order, already_cancelled=False)
