# Models describe the database, and schemas describe the API.
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class ChatResponse(BaseModel):
    reply: str
    conversation_id: UUID
    pending_action: PendingAction | None = None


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
