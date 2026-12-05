"""Refund rules from policies/returns.md, in code so the model cannot bend them.

No database and no clock: the order and the current time are passed in, so tests
can pin both.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.models import Order

Condition = Literal["damaged", "unopened", "opened"]

RETURN_WINDOW = timedelta(days=21)
OPENED_ELECTRONICS_WINDOW = timedelta(days=10)
RESTOCKING_FEE_RATE = Decimal("0.12")
CENTS = Decimal("0.01")


@dataclass(frozen=True)
class RefundQuote:
    amount: Decimal
    restocking_fee: Decimal


class NotRefundable(Exception):
    """The order does not qualify. The message says why, in words the customer can read."""


def quote_refund(order: Order, condition: Condition, now: datetime) -> RefundQuote:
    if order.status == "processing":
        raise NotRefundable(
            f"Order {order.id} has not shipped yet, so it can be cancelled instead of refunded."
        )
    if order.status != "delivered" or order.delivered_at is None:
        raise NotRefundable(
            f"Order {order.id} is {order.status}. Only delivered orders can be refunded."
        )

    electronics = sum(
        (
            item.unit_price * item.quantity
            for item in order.items
            if item.product.category == "electronics"
        ),
        Decimal("0"),
    )
    subtotal = sum(
        (item.unit_price * item.quantity for item in order.items), Decimal("0")
    )

    # Opened electronics have a shorter window and a fee; damaged items never have a fee.
    opened_electronics = condition == "opened" and electronics > 0
    window = OPENED_ELECTRONICS_WINDOW if opened_electronics else RETURN_WINDOW
    days = (now - order.delivered_at).days
    if now - order.delivered_at > window:
        raise NotRefundable(
            f"Order {order.id} was delivered {days} days ago, past the "
            f"{window.days}-day return window."
        )

    fee = (
        (electronics * RESTOCKING_FEE_RATE).quantize(CENTS, ROUND_HALF_UP)
        if opened_electronics
        else Decimal("0.00")
    )
    return RefundQuote(amount=(subtotal - fee).quantize(CENTS), restocking_fee=fee)
