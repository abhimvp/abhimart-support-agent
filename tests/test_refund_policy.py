from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import Order, OrderItem, Product
from app.refund_policy import NotRefundable, quote_item

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def item(category="general", price="89.00", quantity=1):
    product = Product(id=1, name="Thing", category=category, price=Decimal(price))
    return OrderItem(product=product, quantity=quantity, unit_price=Decimal(price))


def order(*items, status="delivered", delivered_days_ago=2):
    return Order(
        id=1,
        status=status,
        delivered_at=(
            NOW - timedelta(days=delivered_days_ago) if status == "delivered" else None
        ),
        items=list(items),
    )


def quote(line, condition, quantity=None, **order_args):
    return quote_item(
        order(line, **order_args), line, quantity or line.quantity, condition, NOW
    )


def test_general_item_is_refunded_in_full():
    result = quote(item(price="59.00", quantity=2), "opened")
    assert (result.amount, result.restocking_fee) == (Decimal("118.00"), Decimal("0.00"))


def test_only_the_quantity_returned_is_refunded():
    result = quote(item(price="20.00", quantity=3), "unopened", quantity=1)
    assert result.amount == Decimal("20.00")


def test_opened_electronics_pay_a_12_percent_fee():
    result = quote(item("electronics", "899.00"), "opened", delivered_days_ago=5)
    assert (result.amount, result.restocking_fee) == (
        Decimal("791.12"),
        Decimal("107.88"),
    )


def test_opened_electronics_have_a_10_day_window():
    with pytest.raises(NotRefundable, match="10-day"):
        quote(item("electronics", "899.00"), "opened", delivered_days_ago=11)


def test_each_item_in_an_order_gets_its_own_window():
    """Day 15: the opened headphones are past 10 days, the T-shirt is within 21."""
    headphones = item("electronics", "129.00")
    shirt = item("general", "20.00")
    both = order(headphones, shirt, delivered_days_ago=15)
    with pytest.raises(NotRefundable, match="10-day"):
        quote_item(both, headphones, 1, "opened", NOW)
    assert quote_item(both, shirt, 1, "opened", NOW).amount == Decimal("20.00")


@pytest.mark.parametrize("condition", ["unopened", "damaged"])
def test_unopened_or_damaged_electronics_have_21_days_and_no_fee(condition):
    result = quote(item("electronics", "899.00"), condition, delivered_days_ago=20)
    assert (result.amount, result.restocking_fee) == (Decimal("899.00"), Decimal("0.00"))


def test_day_21_is_allowed_and_day_22_is_not():
    assert quote(item(), "unopened", delivered_days_ago=21).amount == Decimal("89.00")
    with pytest.raises(NotRefundable, match="21-day"):
        quote(item(), "unopened", delivered_days_ago=22)


def test_processing_order_is_pointed_to_cancelling():
    with pytest.raises(NotRefundable, match="cancelled instead"):
        quote(item(), "unopened", status="processing")


def test_shipped_order_cannot_be_refunded_yet():
    with pytest.raises(NotRefundable, match="Only delivered orders"):
        quote(item(), "damaged", status="shipped")
