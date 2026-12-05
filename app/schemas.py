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


class ChatRequest(BaseModel):
    # The length limit stops someone sending a huge message that you'd pay tokens for.
    message: str | None = Field(default=None, min_length=1, max_length=2000)
    # The customer's answer to a waiting action: true from Confirm, false from Keep.
    confirm: bool | None = None
    # Leave out to start a new conversation; send the one from the last reply to continue it.
    conversation_id: UUID | None = None

    @model_validator(mode="after")
    def message_or_answer(self) -> "ChatRequest":
        if (self.message is None) == (self.confirm is None):
            raise ValueError("send either a message or a confirm answer, not both")
        if self.confirm is not None and self.conversation_id is None:
            raise ValueError("confirm needs the conversation_id of the waiting action")
        return self


class RefundQuoteRead(BaseModel):
    """What a refund would be, shown to the customer before they confirm."""

    condition: Literal["damaged", "unopened", "opened"]
    amount: Decimal
    restocking_fee: Decimal
    needs_review: bool  # over the limit, so staff approve it after the customer confirms


class PendingAction(BaseModel):
    """An action waiting for the customer to choose Confirm or Keep."""

    action: Literal["cancel_order", "request_refund"]
    order: OrderRead
    refund: RefundQuoteRead | None = None  # only for request_refund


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
