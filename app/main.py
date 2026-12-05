from contextlib import asynccontextmanager
from typing import Annotated
from collections.abc import Iterator
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import text, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from fastapi.security import OAuth2PasswordRequestForm
from app.auth import CurrentCustomer, create_access_token, verify_password
from app.models import Customer, Order
from app.db import engine, get_session
from app.order_service import (
    OrderNotCancellable,
    OrderNotFound,
    cancel_customer_order,
    get_customer_order,
    list_customer_orders,
)
from app.schemas import ChatRequest, ChatResponse, OrderRead, Token
from app.agent import build_graph
from app.chat import NothingToConfirm, run_turn, stream_turn
from app.memory import postgres_checkpointer


@asynccontextmanager
async def lifespan(app: FastAPI):
    # The agent remembers conversations in Postgres for as long as the app runs.
    with postgres_checkpointer() as checkpointer:
        app.state.graph = build_graph(checkpointer)
        yield


app = FastAPI(title="abhimart support agent", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def ready() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        raise HTTPException(status_code=503, detail="database unavailable")
    return {"status": "ready"}


@app.get("/orders", response_model=list[OrderRead])
def list_orders(
    customer_id: CurrentCustomer,
    session: Annotated[Session, Depends(get_session)],
) -> list[Order]:
    """The logged-in customer's most recent orders, newest first."""
    return list_customer_orders(session, customer_id)


@app.get("/orders/{order_id}", response_model=OrderRead)
def read_order(
    order_id: int,
    customer_id: CurrentCustomer,
    session: Annotated[Session, Depends(get_session)],
) -> Order:
    try:
        return get_customer_order(session, order_id, customer_id)
    except OrderNotFound:
        raise HTTPException(status_code=404, detail="order not found")


@app.post("/orders/{order_id}/cancel", response_model=OrderRead)
def cancel_order(
    order_id: int,
    customer_id: CurrentCustomer,
    session: Annotated[Session, Depends(get_session)],
) -> Order:
    """Cancel an order that has not shipped. Repeating the request is safe."""
    try:
        cancel_customer_order(session, order_id, customer_id, actor="api")
    except OrderNotFound:
        raise HTTPException(status_code=404, detail="order not found")
    except OrderNotCancellable as error:
        raise HTTPException(
            status_code=409,
            detail=f"order is {error.status} and can no longer be cancelled",
        )
    session.commit()
    return get_customer_order(session, order_id, customer_id)


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, customer_id: CurrentCustomer) -> ChatResponse:
    """Send a message, or answer a waiting action with confirm true or false."""
    try:
        return run_turn(
            app.state.graph,
            customer_id,
            request.conversation_id or uuid4(),
            message=request.message,
            confirm=request.confirm,
        )
    except NothingToConfirm:
        raise HTTPException(
            status_code=409, detail="nothing is waiting for confirmation"
        )


@app.post("/chat/stream", response_class=EventSourceResponse)
def chat_stream(
    request: ChatRequest, customer_id: CurrentCustomer
) -> Iterator[ServerSentEvent]:
    """Like /chat, but streams the reply as Server-Sent Events: `token` events with
    text as it is written, then one `done` event with the full ChatResponse.
    An answer with nothing waiting gets an `error` event."""
    conversation_id = request.conversation_id or uuid4()
    try:
        for item in stream_turn(
            app.state.graph,
            customer_id,
            conversation_id,
            message=request.message,
            confirm=request.confirm,
        ):
            if isinstance(item, ChatResponse):
                yield ServerSentEvent(event="done", data=item)
            else:
                yield ServerSentEvent(event="token", data=item)
    except NothingToConfirm:
        yield ServerSentEvent(
            event="error", data={"detail": "nothing is waiting for confirmation"}
        )


@app.post("/auth/login", response_model=Token)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: Annotated[Session, Depends(get_session)],
) -> Token:
    customer = session.scalar(select(Customer).where(Customer.email == form.username))
    hashed = customer.password_hash if customer else None
    if not verify_password(form.password, hashed):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Token(access_token=create_access_token(customer.id), token_type="bearer")
