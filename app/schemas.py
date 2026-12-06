# Models describe the database, and schemas describe the API.
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    category: str


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product: ProductRead
    quantity: int
    unit_price: Decimal


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    status: str
    total: Decimal
    shipping_address: str
    carrier: str | None
    tracking_number: str | None
    placed_at: datetime
    shipped_at: datetime | None
    delivered_at: datetime | None
    items: list[OrderItemRead]


Condition = Literal["damaged", "unopened", "opened"]


class ReturnChoice(BaseModel):
    """One item the customer picked in the return form."""

    order_id: int
    product_id: int
    quantity: int = Field(ge=1, le=100)
    condition: Condition


class ChatRequest(BaseModel):
    # The length limit stops someone sending a huge message that you'd pay tokens for.
    message: str | None = Field(default=None, min_length=1, max_length=2000)
    # The customer's answer to a waiting action: true from Confirm or Continue,
    # false from Keep or Not now.
    confirm: bool | None = None
    # The customer's answer to the return form: the items they picked.
    selection: list[ReturnChoice] | None = Field(default=None, min_length=1, max_length=50)
    # Leave out to start a new conversation; send the one from the last reply to continue it.
    conversation_id: UUID | None = None

    @model_validator(mode="after")
    def message_or_answer(self) -> "ChatRequest":
        sent = [x is not None for x in (self.message, self.confirm, self.selection)]
        if sum(sent) != 1:
            raise ValueError("send exactly one of message, confirm or selection")
        if self.message is None and self.conversation_id is None:
            raise ValueError("an answer needs the conversation_id of the waiting action")
        return self


class ReturnableItemRead(BaseModel):
    """An item the customer can pick in the return form."""

    order_id: int
    product_id: int
    name: str
    category: str
    unit_price: Decimal
    quantity_left: int  # the most that can be returned
    return_by: datetime  # unopened or damaged
    opened_return_by: datetime  # earlier for opened electronics
    suggested: bool  # the agent thinks the customer means this one: ticked at first


class RefundItemQuoteRead(BaseModel):
    order_id: int
    product_id: int
    name: str
    quantity: int
    condition: Condition
    amount: Decimal  # after the fee
    restocking_fee: Decimal


class RefundQuoteRead(BaseModel):
    """What a refund would be, shown to the customer before they confirm."""

    items: list[RefundItemQuoteRead]
    amount: Decimal
    restocking_fee: Decimal
    needs_review: bool  # over the limit, so staff approve it after the customer confirms


class PendingAction(BaseModel):
    """An action waiting for the customer's answer.

    cancel_order and request_refund wait for Confirm or Keep / Not now;
    select_refund_items waits for the items picked in the form, or Not now.
    """

    action: Literal["cancel_order", "select_refund_items", "request_refund"]
    order: OrderRead | None = None  # cancel_order
    items: list[ReturnableItemRead] | None = None  # select_refund_items
    refund: RefundQuoteRead | None = None  # request_refund


class OrderCard(BaseModel):
    """An order the agent's tools used this turn, read from the database by code."""

    order: OrderRead
    can_cancel: bool
    can_return: bool  # at least one item can still be returned


class ChatResponse(BaseModel):
    reply: str
    conversation_id: UUID
    pending_action: PendingAction | None = None
    # Written by code from the database, never by the model; empty while an
    # action is waiting, because its question already shows the order or items.
    cards: list[OrderCard] = []
    suggestions: list[str] = []  # replies the customer can send with one click


class Token(BaseModel):
    access_token: str
    token_type: str


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=200)


class CustomerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


class StaffMemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


RefundStatus = Literal["approved", "pending_review", "rejected"]


class RefundItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: int
    product_id: int
    product_name: str
    quantity: int
    condition: Condition
    amount: Decimal  # after the fee
    restocking_fee: Decimal


class RefundRead(BaseModel):
    """A refund as the customer sees it: the decision and its reason, but not which
    staff member made it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: RefundStatus
    amount: Decimal  # total, after fees
    restocking_fee: Decimal
    created_at: datetime
    decided_at: datetime | None
    decision_reason: str | None
    items: list[RefundItemRead]


class StaffRefundRead(RefundRead):
    """A refund as staff see it: also whose it is and who decided it."""

    customer: CustomerRead
    decider: StaffMemberRead | None  # None when the rules approved it at once


class OrderEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: int
    action: str
    actor: str
    staff_id: int | None
    created_at: datetime


class RefundReviewRead(BaseModel):
    """Everything needed to decide a refund: the refund, the history of its orders
    and the customer's other refunds."""

    model_config = ConfigDict(from_attributes=True)

    refund: StaffRefundRead
    events: list[OrderEventRead]
    other_refunds: list[StaffRefundRead]


class RejectRequest(BaseModel):
    # Shown to the customer, so it must say something.
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)
    ]


TicketStatus = Literal["open", "closed"]


class TicketRead(BaseModel):
    """A ticket as the customer sees it: what it is about and the answer, but not
    which staff member closed it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: TicketStatus
    topic: str
    order_id: int | None
    summary: str
    created_at: datetime
    closed_at: datetime | None
    resolution: str | None


class StaffTicketRead(TicketRead):
    """A ticket as staff see it: also whose it is, the customer's own words copied
    from the conversation, and who closed it."""

    customer: CustomerRead
    customer_messages: str
    closer: StaffMemberRead | None


class CloseTicketRequest(BaseModel):
    # Shown to the customer, so it must say something.
    resolution: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)
    ]

