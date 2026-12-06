from contextlib import asynccontextmanager
from typing import Annotated
from collections.abc import Iterator
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import text, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from fastapi.security import OAuth2PasswordRequestForm
from app.auth import (
    SESSION_COOKIE,
    CurrentCustomer,
    create_access_token,
    verify_password,
)
from app.models import Customer, Order
from app.db import engine, get_session
from app.order_service import (
    OrderNotCancellable,
    OrderNotFound,
    cancel_customer_order,
    get_customer_order,
    list_customer_orders,
)
from app.config import settings
from app.schemas import (
    ChatRequest,
    ChatResponse,
    CustomerRead,
    LoginRequest,
    OrderRead,
    Token,
)
from app.agent import build_graph
from app.chat import AnswerDoesNotFit, NothingToConfirm, run_turn, stream_turn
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


# What to tell the customer when their answer cannot be used.
ANSWER_ERRORS = {
    NothingToConfirm: "nothing is waiting for confirmation",
    AnswerDoesNotFit: "that answer does not fit what is waiting",
}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, customer_id: CurrentCustomer) -> ChatResponse:
    """Send a message, or answer a waiting action: confirm true or false, or the
    items picked in the return form as selection."""
    try:
        return run_turn(
            app.state.graph,
            customer_id,
            request.conversation_id or uuid4(),
            message=request.message,
            confirm=request.confirm,
            selection=request.selection,
        )
    except (NothingToConfirm, AnswerDoesNotFit) as error:
        raise HTTPException(status_code=409, detail=ANSWER_ERRORS[type(error)])


@app.post("/chat/stream", response_class=EventSourceResponse)
def chat_stream(
    request: ChatRequest, customer_id: CurrentCustomer
) -> Iterator[ServerSentEvent]:
    """Like /chat, but streams the reply as Server-Sent Events: `token` events with
    text as it is written, then one `done` event with the full ChatResponse.
    An answer that cannot be used gets an `error` event."""
    conversation_id = request.conversation_id or uuid4()
    try:
        for item in stream_turn(
            app.state.graph,
            customer_id,
            conversation_id,
            message=request.message,
            confirm=request.confirm,
            selection=request.selection,
        ):
            if isinstance(item, ChatResponse):
                yield ServerSentEvent(event="done", data=item)
            else:
                yield ServerSentEvent(event="token", data=item)
    except (NothingToConfirm, AnswerDoesNotFit) as error:
        yield ServerSentEvent(event="error", data={"detail": ANSWER_ERRORS[type(error)]})


def authenticate(session: Session, email: str, password: str) -> Customer:
    """The customer, or the same 401 for a wrong password and an unknown email."""
    customer = session.scalar(select(Customer).where(Customer.email == email))
    hashed = customer.password_hash if customer else None
    if not verify_password(password, hashed):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return customer


@app.post("/auth/login", response_model=Token)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: Annotated[Session, Depends(get_session)],
) -> Token:
    """For API clients and /docs: returns the token itself."""
    customer = authenticate(session, form.username, form.password)
    return Token(access_token=create_access_token(customer.id), token_type="bearer")


# Same flags when setting and deleting, or the browser treats them as different cookies.
COOKIE_FLAGS = {"httponly": True, "secure": True, "samesite": "strict", "path": "/"}


@app.post("/auth/session", response_model=CustomerRead)
def start_session(
    body: LoginRequest,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> Customer:
    """For the web app: puts the token in an httpOnly cookie that JavaScript cannot
    read, and never returns it in the body."""
    customer = authenticate(session, body.email, body.password)
    response.set_cookie(
        SESSION_COOKIE,
        create_access_token(customer.id),
        max_age=settings.jwt_expire_minutes * 60,
        **COOKIE_FLAGS,
    )
    return customer


@app.delete("/auth/session", status_code=status.HTTP_204_NO_CONTENT)
def end_session(response: Response) -> None:
    """Logs the browser out by deleting the cookie. A copied token stays valid
    until it expires: tokens cannot be revoked yet."""
    response.delete_cookie(SESSION_COOKIE, **COOKIE_FLAGS)


@app.get("/auth/me", response_model=CustomerRead)
def me(
    customer_id: CurrentCustomer,
    session: Annotated[Session, Depends(get_session)],
) -> Customer:
    """Who is logged in. The web app calls it on load to restore a session."""
    customer = session.get(Customer, customer_id)
    if customer is None:  # a valid token for a customer that no longer exists
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return customer
