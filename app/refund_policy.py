"""Refund rules from policies/returns.md, in code so the model cannot bend them.

The rules apply to each item on its own: an opened laptop and an unopened backpack
in the same order get different windows and fees.

No database and no clock: the order and the current time are passed in, so tests
can pin both.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.models import Order, OrderItem

Condition = Literal["damaged", "unopened", "opened"]

RETURN_WINDOW = timedelta(days=21)
OPENED_ELECTRONICS_WINDOW = timedelta(days=10)
RESTOCKING_FEE_RATE = Decimal("0.12")
CENTS = Decimal("0.01")


@dataclass(frozen=True)
class ItemQuote:
    amount: Decimal  # what the customer gets back, after the fee
    restocking_fee: Decimal


class NotRefundable(Exception):
    """The item does not qualify. The message says why, in words the customer can read."""


def check_delivered(order: Order) -> None:
    """Only delivered orders can be returned, whatever the item."""
    if order.status == "processing":
        raise NotRefundable(
            f"Order {order.id} has not shipped yet, so it can be cancelled instead of refunded."
        )
    if order.status != "delivered" or order.delivered_at is None:
        raise NotRefundable(
            f"Order {order.id} is {order.status}. Only delivered orders can be refunded."
        )


def is_opened_electronics(item: OrderItem, condition: Condition) -> bool:
    return condition == "opened" and item.product.category == "electronics"


def return_window(item: OrderItem, condition: Condition) -> timedelta:
    """Opened electronics have 10 days; everything else, damaged included, has 21."""
    if is_opened_electronics(item, condition):
        return OPENED_ELECTRONICS_WINDOW
    return RETURN_WINDOW


def return_by(order: Order, item: OrderItem, condition: Condition) -> datetime:
    """The last moment the item can be returned in that condition."""
    return order.delivered_at + return_window(item, condition)


def quote_item(
    order: Order, item: OrderItem, quantity: int, condition: Condition, now: datetime
) -> ItemQuote:
    """The refund for `quantity` of one item, or NotRefundable with the reason."""
    check_delivered(order)
    window = return_window(item, condition)
    if now - order.delivered_at > window:
        days = (now - order.delivered_at).days
        raise NotRefundable(
            f"The {item.product.name} from order {order.id} was delivered {days} days "
            f"ago, past its {window.days}-day return window."
        )

    price = item.unit_price * quantity
    # Only opened electronics pay the fee; damaged items never do.
    fee = (
        (price * RESTOCKING_FEE_RATE).quantize(CENTS, ROUND_HALF_UP)
        if is_opened_electronics(item, condition)
        else Decimal("0.00")
    )
    return ItemQuote(amount=(price - fee).quantize(CENTS), restocking_fee=fee)
