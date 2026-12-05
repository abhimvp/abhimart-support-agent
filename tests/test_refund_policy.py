from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import Order, OrderItem, Product
from app.refund_policy import NotRefundable, quote_refund

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def order(
    category="general",
    price="89.00",
    quantity=1,
    status="delivered",
    delivered_days_ago=2,
):
    product = Product(id=1, name="Thing", category=category, price=Decimal(price))
    return Order(
        id=1,
        status=status,
        delivered_at=(
            NOW - timedelta(days=delivered_days_ago) if status == "delivered" else None
        ),
        items=[
            OrderItem(product=product, quantity=quantity, unit_price=Decimal(price))
        ],
    )


def test_general_item_is_refunded_in_full():
    quote = quote_refund(order(quantity=2, price="59.00"), "opened", NOW)
    assert (quote.amount, quote.restocking_fee) == (Decimal("118.00"), Decimal("0.00"))


def test_opened_electronics_pay_a_12_percent_fee():
    quote = quote_refund(
        order("electronics", "899.00", delivered_days_ago=5), "opened", NOW
    )
    assert (quote.amount, quote.restocking_fee) == (
        Decimal("791.12"),
        Decimal("107.88"),
    )


def test_opened_electronics_have_a_10_day_window():
    with pytest.raises(NotRefundable, match="10-day"):
        quote_refund(
            order("electronics", "899.00", delivered_days_ago=11), "opened", NOW
        )


@pytest.mark.parametrize("condition", ["unopened", "damaged"])
def test_unopened_or_damaged_electronics_have_21_days_and_no_fee(condition):
    quote = quote_refund(
        order("electronics", "899.00", delivered_days_ago=20), condition, NOW
    )
    assert (quote.amount, quote.restocking_fee) == (Decimal("899.00"), Decimal("0.00"))


def test_day_21_is_allowed_and_day_22_is_not():
    assert quote_refund(
        order(delivered_days_ago=21), "unopened", NOW
    ).amount == Decimal("89.00")
    with pytest.raises(NotRefundable, match="21-day"):
        quote_refund(order(delivered_days_ago=22), "unopened", NOW)


def test_processing_order_is_pointed_to_cancelling():
    with pytest.raises(NotRefundable, match="cancelled instead"):
        quote_refund(order(status="processing"), "unopened", NOW)


def test_shipped_order_cannot_be_refunded_yet():
    with pytest.raises(NotRefundable, match="Only delivered orders"):
        quote_refund(order(status="shipped"), "damaged", NOW)
