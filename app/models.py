from datetime import datetime
from decimal import Decimal
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class StaffMember(Base):
    """A support team member. Kept apart from customers: staff do not own orders or
    conversations, and their tokens carry role "staff", so a staff id can never be
    read as a customer id."""

    __tablename__ = "staff_members"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "category IN ('general', 'electronics')", name="ck_products_category"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20))
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'shipped', 'delivered', 'cancelled')",
            name="ck_orders_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    shipping_address: Mapped[str] = mapped_column(String(500))
    carrier: Mapped[str | None] = mapped_column(String(50))
    tracking_number: Mapped[str | None] = mapped_column(String(100))
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list["OrderItem"]] = relationship()


class OrderItem(Base):
    __tablename__ = "order_items"

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    product: Mapped["Product"] = relationship()


class OrderEvent(Base):
    """An append-only record of every change made to an order, and who made it."""

    __tablename__ = "order_events"
    __table_args__ = (
        CheckConstraint(
            "actor IN ('api', 'agent', 'staff')", name="ck_order_events_actor"
        ),
        # A staff change always says which staff member made it, and only then.
        CheckConstraint(
            "(actor = 'staff') = (staff_id IS NOT NULL)", name="ck_order_events_staff"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    action: Mapped[str] = mapped_column(String(50))
    actor: Mapped[str] = mapped_column(String(20))
    staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff_members.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


EMBEDDING_DIMENSIONS = 768


class HelpArticle(Base):
    __tablename__ = "help_articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(200), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    chunks: Mapped[list["HelpChunk"]] = relationship(cascade="all, delete-orphan")


class HelpChunk(Base):
    __tablename__ = "help_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("help_articles.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    heading: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))


class Refund(Base):
    """One return request: one or more items, possibly from several orders. It is
    approved or reviewed as a whole, so splitting a large return across orders
    does not avoid staff review."""

    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint(
            "status IN ('approved', 'pending_review', 'rejected')",
            name="ck_refunds_status",
        ),
        # A rejection always has a reason, which the customer is shown.
        CheckConstraint(
            "status <> 'rejected' OR decision_reason IS NOT NULL",
            name="ck_refunds_rejection_reason",
        ),
        # A staff decision says who made it; pending ones have no decision yet.
        CheckConstraint(
            "status <> 'pending_review' OR (decided_by IS NULL AND decided_at IS NULL)",
            name="ck_refunds_pending_undecided",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # total, after fees
    restocking_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # total
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Empty when approved at once by the rules; the staff member who decided otherwise.
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("staff_members.id"))
    decision_reason: Mapped[str | None] = mapped_column(Text)

    items: Mapped[list["RefundItem"]] = relationship(
        back_populates="refund", cascade="all, delete-orphan"
    )
    customer: Mapped["Customer"] = relationship()
    decider: Mapped["StaffMember | None"] = relationship()


class RefundItem(Base):
    """One order item in a refund, with its own quantity, condition and amount."""

    __tablename__ = "refund_items"
    __table_args__ = (
        # Points at one line of one order, so an item that is not on that order
        # cannot be refunded.
        ForeignKeyConstraint(
            ["order_id", "product_id"],
            ["order_items.order_id", "order_items.product_id"],
        ),
        CheckConstraint("quantity > 0", name="ck_refund_items_quantity"),
        CheckConstraint(
            "condition IN ('damaged', 'unopened', 'opened')",
            name="ck_refund_items_condition",
        ),
        # Finds how much of an order item is already being refunded.
        Index("ix_refund_items_order_item", "order_id", "product_id"),
    )

    refund_id: Mapped[int] = mapped_column(
        ForeignKey("refunds.id", ondelete="CASCADE"), primary_key=True
    )
    order_id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(primary_key=True)
    quantity: Mapped[int]
    condition: Mapped[str] = mapped_column(String(20))
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # after the fee
    restocking_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    refund: Mapped["Refund"] = relationship(back_populates="items")
    order_item: Mapped["OrderItem"] = relationship()

    @property
    def product_name(self) -> str:
        return self.order_item.product.name


class SupportTicket(Base):
    """A case handed to the support team, by the agent or later by other channels.

    The customer's own words are copied by code from the conversation, so staff
    always see what was actually said, next to the agent's short summary.
    """

    __tablename__ = "support_tickets"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed')", name="ck_support_tickets_status"),
        CheckConstraint(
            "topic IN ('refund_exception', 'damaged_item', 'delivery_problem', 'other')",
            name="ck_support_tickets_topic",
        ),
        # A closed ticket says who closed it, when, and what the customer is told.
        CheckConstraint(
            "(status = 'closed') = "
            "(closed_by IS NOT NULL AND closed_at IS NOT NULL AND resolution IS NOT NULL)",
            name="ck_support_tickets_closed",
        ),
        # At most one open ticket per conversation, even under concurrent requests.
        Index(
            "uq_support_tickets_open_conversation",
            "conversation",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    # The conversation it came from (its checkpoint key), so a duplicate is found.
    conversation: Mapped[str] = mapped_column(String(100))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    topic: Mapped[str] = mapped_column(String(30))
    summary: Mapped[str] = mapped_column(Text)  # written by the agent
    customer_messages: Mapped[str] = mapped_column(Text)  # copied by code
    status: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("staff_members.id"))
    resolution: Mapped[str | None] = mapped_column(Text)  # shown to the customer

    customer: Mapped["Customer"] = relationship()
    closer: Mapped["StaffMember | None"] = relationship()
