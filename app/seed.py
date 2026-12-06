from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.orm import Session
from app.auth import hash_password
from app.db import SessionLocal
from app.models import (
    Customer,
    Order,
    OrderEvent,
    OrderItem,
    Product,
    Refund,
    StaffMember,
    SupportTicket,
)

ASHA_ADDRESS = "12 Lake Rd, Austin, TX"
BEN_ADDRESS = "88 Pine St, Seattle, WA"


def days_ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def seed(session: Session) -> None:
    rows = [
        Customer(
            id=1001,
            name="Asha Rao",
            email="asha@example.com",
            password_hash=hash_password("asha-dev-pass"),
        ),
        Customer(
            id=1002,
            name="Ben Carter",
            email="ben@example.com",
            password_hash=hash_password("ben-dev-pass"),
        ),
        # A support team member, who reviews refunds over the limit.
        StaffMember(
            id=1,
            name="Sam Lee",
            email="sam@staff.example.com",
            password_hash=hash_password("sam-staff-pass"),
        ),
        Product(
            id=1, name="Whirl 500 Blender", category="general", price=Decimal("89.00")
        ),
        Product(
            id=2,
            name="Nimbus 14 Laptop",
            category="electronics",
            price=Decimal("899.00"),
        ),
        Product(
            id=3,
            name="Ridge Trail Backpack",
            category="general",
            price=Decimal("59.00"),
        ),
        Product(
            id=4,
            name="Pulse Wireless Headphones",
            category="electronics",
            price=Decimal("129.00"),
        ),
        Product(
            id=5,
            name="Everyday Cotton T-Shirt",
            category="general",
            price=Decimal("20.00"),
        ),
        Order(
            id=1042,
            customer_id=1001,
            status="delivered",
            total=Decimal("89.00"),
            shipping_address=ASHA_ADDRESS,
            carrier="UPS",
            tracking_number="1Z999AA10001",
            placed_at=days_ago(6),
            shipped_at=days_ago(4),
            delivered_at=days_ago(2),
        ),
        # Two kinds of item, so a return can include some of them, or both with
        # different conditions: opened headphones pay a fee, the T-shirts do not.
        Order(
            id=1047,
            customer_id=1001,
            status="delivered",
            total=Decimal("169.00"),
            shipping_address=ASHA_ADDRESS,
            carrier="UPS",
            tracking_number="1Z999AA10047",
            placed_at=days_ago(7),
            shipped_at=days_ago(6),
            delivered_at=days_ago(4),
        ),
        Order(
            id=1043,
            customer_id=1001,
            status="shipped",
            total=Decimal("59.00"),
            shipping_address=ASHA_ADDRESS,
            carrier="FedEx",
            tracking_number="7700112233",
            placed_at=days_ago(3),
            shipped_at=days_ago(1),
        ),
        Order(
            id=1045,
            customer_id=1001,
            status="delivered",
            total=Decimal("899.00"),
            shipping_address=ASHA_ADDRESS,
            carrier="UPS",
            tracking_number="1Z999AA10045",
            placed_at=days_ago(30),
            shipped_at=days_ago(28),
            delivered_at=days_ago(25),
        ),
        Order(
            id=2001,
            customer_id=1002,
            status="delivered",
            total=Decimal("899.00"),
            shipping_address=BEN_ADDRESS,
            carrier="UPS",
            tracking_number="1Z999BB20001",
            placed_at=days_ago(9),
            shipped_at=days_ago(7),
            delivered_at=days_ago(5),
        ),
        # Still processing, so they can be cancelled. Re-running the seed resets
        # them to processing, which is how evals start each cancel case fresh.
        Order(
            id=1046,
            customer_id=1001,
            status="processing",
            total=Decimal("118.00"),
            shipping_address=ASHA_ADDRESS,
            carrier=None,
            tracking_number=None,
            placed_at=days_ago(0),
            shipped_at=None,
            delivered_at=None,
        ),
        Order(
            id=2002,
            customer_id=1002,
            status="processing",
            total=Decimal("89.00"),
            shipping_address=BEN_ADDRESS,
            carrier=None,
            tracking_number=None,
            placed_at=days_ago(0),
            shipped_at=None,
            delivered_at=None,
        ),
        OrderItem(order_id=1046, product_id=3, quantity=2, unit_price=Decimal("59.00")),
        OrderItem(order_id=2002, product_id=1, quantity=1, unit_price=Decimal("89.00")),
        OrderItem(order_id=1042, product_id=1, quantity=1, unit_price=Decimal("89.00")),
        OrderItem(order_id=1047, product_id=4, quantity=1, unit_price=Decimal("129.00")),
        OrderItem(order_id=1047, product_id=5, quantity=2, unit_price=Decimal("20.00")),
        OrderItem(order_id=1043, product_id=3, quantity=1, unit_price=Decimal("59.00")),
        OrderItem(
            order_id=1045, product_id=2, quantity=1, unit_price=Decimal("899.00")
        ),
        OrderItem(
            order_id=2001, product_id=2, quantity=1, unit_price=Decimal("899.00")
        ),
    ]
    # Seeded orders go back to their starting state, so their action log goes too:
    # an order reset to "processing" with an event saying it was cancelled would be
    # inconsistent. This runs in the caller's transaction, together with the merges.
    seeded_orders = [row.id for row in rows if isinstance(row, Order)]
    seeded_customers = [row.id for row in rows if isinstance(row, Customer)]
    session.execute(
        delete(SupportTicket).where(SupportTicket.customer_id.in_(seeded_customers))
    )
    # Their refund items go with them (ON DELETE CASCADE).
    session.execute(delete(Refund).where(Refund.customer_id.in_(seeded_customers)))
    session.execute(delete(OrderEvent).where(OrderEvent.order_id.in_(seeded_orders)))
    for row in rows:
        session.merge(row)


if __name__ == "__main__":
    with SessionLocal.begin() as session:
        seed(session)
    print("Seeded sample data.")
