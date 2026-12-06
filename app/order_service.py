from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, contains_eager, selectinload

from app.config import settings
from app.models import Order, OrderEvent, OrderItem, Refund, RefundItem
from app.refund_policy import (
    Condition,
    ItemQuote,
    NotRefundable,
    check_delivered,
    quote_item,
    return_by,
)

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




ACTIVE_REFUND_STATUSES = ("approved", "pending_review")


@dataclass(frozen=True)
class ReturnSelection:
    """One item the customer chose to return, how many, and its condition."""

    order_id: int
    product_id: int
    quantity: int
    condition: Condition


@dataclass(frozen=True)
class QuotedItem:
    selection: ReturnSelection
    product_name: str
    quote: ItemQuote


@dataclass(frozen=True)
class ReturnQuote:
    items: list[QuotedItem]

    @property
    def amount(self) -> Decimal:
        return sum((i.quote.amount for i in self.items), Decimal("0.00"))

    @property
    def restocking_fee(self) -> Decimal:
        return sum((i.quote.restocking_fee for i in self.items), Decimal("0.00"))

    @property
    def needs_review(self) -> bool:
        """The whole request is checked, so splitting a return does not avoid it."""
        return self.amount > settings.refund_review_threshold


def active_refund_items(session: Session, order_ids: list[int]) -> list[RefundItem]:
    """Items of these orders that are in an approved or waiting refund."""
    return list(
        session.scalars(
            select(RefundItem)
            .join(RefundItem.refund)
            .where(
                RefundItem.order_id.in_(order_ids),
                Refund.status.in_(ACTIVE_REFUND_STATUSES),
            )
            .options(contains_eager(RefundItem.refund))
        )
    )


def refunded_quantities(
    session: Session, order_ids: list[int]
) -> tuple[dict[tuple[int, int], int], set[tuple[int, int]]]:
    """How much of each (order, product) is already in an approved or waiting
    refund, and which of them have a refund waiting for staff."""
    refunded: dict[tuple[int, int], int] = {}
    waiting: set[tuple[int, int]] = set()
    for refund_item in active_refund_items(session, order_ids):
        key = (refund_item.order_id, refund_item.product_id)
        refunded[key] = refunded.get(key, 0) + refund_item.quantity
        if refund_item.refund.status == "pending_review":
            waiting.add(key)
    return refunded, waiting


def existing_refund_state(key: tuple[int, int], waiting: set[tuple[int, int]]) -> str:
    return "waiting for approval by the support team" if key in waiting else "approved"


@dataclass(frozen=True)
class ReturnableItem:
    order_id: int
    product_id: int
    name: str
    category: str
    unit_price: Decimal
    quantity_left: int  # bought, minus what is already in an approved or waiting refund
    return_by: datetime  # unopened or damaged
    opened_return_by: datetime  # earlier for electronics


@dataclass(frozen=True)
class NotReturnable:
    order_id: int
    name: str
    reason: str


def returnable_items(
    session: Session, customer_id: int, now: datetime | None = None
) -> tuple[list[ReturnableItem], list[NotReturnable]]:
    """The items from the customer's recent orders that can be returned now, and
    the ones that cannot, with the reason. Only ever this customer's orders.

    "Can be returned" uses the longest window; an opened electronics item may
    still be refused once its condition is known, with the reason.
    """
    now = now or datetime.now(timezone.utc)
    orders = list_customer_orders(session, customer_id)
    refunded, waiting = refunded_quantities(session, [order.id for order in orders])
    returnable: list[ReturnableItem] = []
    not_returnable: list[NotReturnable] = []
    for order in orders:
        if order.status == "cancelled":
            continue
        for item in order.items:
            name = item.product.name
            key = (order.id, item.product_id)
            try:
                check_delivered(order)
            except NotRefundable as error:
                not_returnable.append(NotReturnable(order.id, name, str(error)))
                continue
            left = item.quantity - refunded.get(key, 0)
            last_day = return_by(order, item, "unopened")
            if left <= 0:
                reason = f"It already has a refund that is {existing_refund_state(key, waiting)}."
                not_returnable.append(NotReturnable(order.id, name, reason))
            elif now > last_day:
                days = (now - order.delivered_at).days
                reason = f"It was delivered {days} days ago, past the 21-day return window."
                not_returnable.append(NotReturnable(order.id, name, reason))
            else:
                returnable.append(
                    ReturnableItem(
                        order_id=order.id,
                        product_id=item.product_id,
                        name=name,
                        category=item.product.category,
                        unit_price=item.unit_price,
                        quantity_left=left,
                        return_by=last_day,
                        opened_return_by=return_by(order, item, "opened"),
                    )
                )
    return returnable, not_returnable


def quote_return(
    session: Session,
    customer_id: int,
    selections: list[ReturnSelection],
    now: datetime | None = None,
    lock: bool = False,
) -> ReturnQuote:
    """Checks a return item by item: the order is the customer's, the item is on
    it, no more than what is left to return, and the returns policy allows it.

    Raises OrderNotFound, or NotRefundable with the reason for the first item that
    fails. With lock, the orders stay locked until the caller commits.
    """
    if not selections:
        raise NotRefundable("No items were chosen to return.")
    keys = [(s.order_id, s.product_id) for s in selections]
    if len(set(keys)) != len(keys):
        raise NotRefundable("The same item was chosen twice.")

    order_ids = sorted({s.order_id for s in selections})
    query = (
        select(Order)
        .where(Order.id.in_(order_ids), Order.customer_id == customer_id)
        .order_by(Order.id)
        .options(selectinload(Order.items).selectinload(OrderItem.product))
    )
    if lock:
        # Locked in order-id order, so two requests that share orders wait for
        # each other instead of deadlocking, and cannot both refund the same item.
        query = query.with_for_update()
    orders = {order.id: order for order in session.scalars(query)}

    refunded, waiting = refunded_quantities(session, order_ids)

    now = now or datetime.now(timezone.utc)
    quoted = []
    for selection in selections:
        order = orders.get(selection.order_id)
        if order is None:
            raise OrderNotFound(selection.order_id)
        item = next(
            (i for i in order.items if i.product_id == selection.product_id), None
        )
        if item is None:
            raise NotRefundable(f"Order {order.id} does not include that item.")
        if selection.quantity < 1:
            raise NotRefundable("The quantity to return must be at least 1.")

        key = (order.id, item.product_id)
        name = item.product.name
        left = item.quantity - refunded.get(key, 0)
        if left <= 0:
            state = existing_refund_state(key, waiting)
            raise NotRefundable(
                f"The {name} from order {order.id} already has a refund that is {state}."
            )
        if selection.quantity > left:
            raise NotRefundable(
                f"Only {left} x {name} from order {order.id} can still be returned."
            )
        quote = quote_item(order, item, selection.quantity, selection.condition, now)
        quoted.append(QuotedItem(selection, name, quote))
    return ReturnQuote(quoted)


def request_refund(
    session: Session,
    customer_id: int,
    selections: list[ReturnSelection],
    actor: str,
    now: datetime | None = None,
) -> Refund:
    """Create one refund for the chosen items, if every one of them qualifies.
    Up to the review threshold it is approved at once; above it, it waits for staff.

    The caller commits, so the refund, its items and the events are saved together.
    Everything is re-checked under the orders' row locks, so asking twice, or two
    requests at once, can never refund an item twice: the second one is refused.
    """
    quote = quote_return(session, customer_id, selections, now, lock=True)
    approved = not quote.needs_review
    refund = Refund(
        customer_id=customer_id,
        amount=quote.amount,
        restocking_fee=quote.restocking_fee,
        status="approved" if approved else "pending_review",
        decided_at=datetime.now(timezone.utc) if approved else None,
        items=[
            RefundItem(
                order_id=item.selection.order_id,
                product_id=item.selection.product_id,
                quantity=item.selection.quantity,
                condition=item.selection.condition,
                amount=item.quote.amount,
                restocking_fee=item.quote.restocking_fee,
            )
            for item in quote.items
        ],
    )
    session.add(refund)
    for order_id in sorted({item.selection.order_id for item in quote.items}):
        session.add(
            OrderEvent(
                order_id=order_id,
                customer_id=customer_id,
                action="refund_approved" if approved else "refund_requested",
                actor=actor,
            )
        )
    session.flush()  # assigns refund.id now
    return refund
