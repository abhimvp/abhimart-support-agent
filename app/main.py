from contextlib import asynccontextmanager
from typing import Annotated
from collections.abc import Iterator
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import text, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from fastapi.security import OAuth2PasswordRequestForm
from app.auth import (
    SESSION_COOKIE,
    STAFF_SESSION_COOKIE,
    CurrentCustomer,
    CurrentStaff,
    create_access_token,
    verify_password,
)
from app.models import Customer, Order, Refund, StaffMember, SupportTicket
from app.db import engine, get_session
from app.order_service import (
    OrderNotCancellable,
    OrderNotFound,
    cancel_customer_order,
    get_customer_order,
    list_customer_orders,
)
from app.refund_review import (
    RefundAlreadyDecided,
    RefundNotFound,
    RefundReview,
    decide_refund,
    get_refund_review,
    list_customer_refunds,
    list_refunds,
)
from app.support_service import (
    TicketAlreadyClosed,
    TicketNotFound,
    close_ticket,
    get_ticket,
    list_customer_tickets,
    list_tickets,
)
from app.config import settings
from app.schemas import (
    ChatRequest,
    ChatResponse,
    CloseTicketRequest,
    CustomerRead,
    LoginRequest,
    OrderRead,
    RefundRead,
    RefundReviewRead,
    RefundStatus,
    RejectRequest,
    StaffMemberRead,
    StaffRefundRead,
    StaffTicketRead,
    TicketRead,
    TicketStatus,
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


@app.get("/refunds", response_model=list[RefundRead])
def my_refunds(
    customer_id: CurrentCustomer,
    session: Annotated[Session, Depends(get_session)],
) -> list[Refund]:
    """The logged-in customer's refunds, newest first, with each decision and,
    for a rejection, the reason."""
    return list_customer_refunds(session, customer_id)


@app.get("/tickets", response_model=list[TicketRead])
def my_tickets(
    customer_id: CurrentCustomer,
    session: Annotated[Session, Depends(get_session)],
) -> list[SupportTicket]:
    """The logged-in customer's support tickets, newest first, with the answer
    once a ticket is closed."""
    return list_customer_tickets(session, customer_id)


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


def authenticate(
    session: Session, email: str, password: str, model: type = Customer
) -> Customer | StaffMember:
    """The customer (or staff member), or the same 401 for a wrong password and an
    unknown email. Each login looks only in its own table."""
    account = session.scalar(select(model).where(model.email == email))
    hashed = account.password_hash if account else None
    if not verify_password(password, hashed):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return account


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


# Staff routes. Every one needs a staff token; customer tokens get 403.


@app.post("/staff/login", response_model=Token)
def staff_login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: Annotated[Session, Depends(get_session)],
) -> Token:
    """For staff API clients and /docs (StaffLogin): returns a staff token."""
    staff = authenticate(session, form.username, form.password, model=StaffMember)
    return Token(
        access_token=create_access_token(staff.id, role="staff"), token_type="bearer"
    )


@app.post("/staff/session", response_model=StaffMemberRead)
def start_staff_session(
    body: LoginRequest,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> StaffMember:
    """For the web app's staff screen: the staff token in its own httpOnly cookie,
    never in the body."""
    staff = authenticate(session, body.email, body.password, model=StaffMember)
    response.set_cookie(
        STAFF_SESSION_COOKIE,
        create_access_token(staff.id, role="staff"),
        max_age=settings.jwt_expire_minutes * 60,
        **COOKIE_FLAGS,
    )
    return staff


@app.delete("/staff/session", status_code=status.HTTP_204_NO_CONTENT)
def end_staff_session(response: Response) -> None:
    """Logs the staff screen out by deleting its cookie."""
    response.delete_cookie(STAFF_SESSION_COOKIE, **COOKIE_FLAGS)


@app.get("/staff/me", response_model=StaffMemberRead)
def staff_me(
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
) -> StaffMember:
    return existing_staff(session, staff_id)


def existing_staff(session: Session, staff_id: int) -> StaffMember:
    staff = session.get(StaffMember, staff_id)
    if staff is None:  # a valid token for a staff member who no longer exists
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return staff


@app.get("/staff/refunds", response_model=list[StaffRefundRead])
def staff_refunds(
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
    refund_status: Annotated[RefundStatus, Query(alias="status")] = "pending_review",
) -> list[Refund]:
    """The review queue: refunds with this status, oldest first."""
    return list_refunds(session, refund_status)


@app.get("/staff/refunds/{refund_id}", response_model=RefundReviewRead)
def staff_refund(
    refund_id: int,
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
) -> RefundReview:
    """One refund with what is needed to decide it: its items, the history of its
    orders and the customer's other refunds."""
    try:
        return get_refund_review(session, refund_id)
    except RefundNotFound:
        raise HTTPException(status_code=404, detail="refund not found")


def decide(
    session: Session, refund_id: int, staff_id: int, approve: bool, reason: str | None
) -> Refund:
    existing_staff(session, staff_id)  # decided_by must name a real staff member
    try:
        refund = decide_refund(session, refund_id, staff_id, approve, reason)
    except RefundNotFound:
        raise HTTPException(status_code=404, detail="refund not found")
    except RefundAlreadyDecided as error:
        raise HTTPException(
            status_code=409, detail=f"refund is already {error.status}"
        )
    session.commit()
    return refund


@app.post("/staff/refunds/{refund_id}/approve", response_model=StaffRefundRead)
def approve_refund(
    refund_id: int,
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
) -> Refund:
    """Approve a refund waiting for review. Only once: a decided refund gets 409."""
    return decide(session, refund_id, staff_id, approve=True, reason=None)


@app.post("/staff/refunds/{refund_id}/reject", response_model=StaffRefundRead)
def reject_refund(
    refund_id: int,
    body: RejectRequest,
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
) -> Refund:
    """Reject a refund waiting for review, with a reason the customer is shown."""
    return decide(session, refund_id, staff_id, approve=False, reason=body.reason)


@app.get("/staff/tickets", response_model=list[StaffTicketRead])
def staff_tickets(
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
    ticket_status: Annotated[TicketStatus, Query(alias="status")] = "open",
) -> list[SupportTicket]:
    """Support tickets with this status, oldest first."""
    return list_tickets(session, ticket_status)


@app.get("/staff/tickets/{ticket_id}", response_model=StaffTicketRead)
def staff_ticket(
    ticket_id: int,
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
) -> SupportTicket:
    try:
        return get_ticket(session, ticket_id)
    except TicketNotFound:
        raise HTTPException(status_code=404, detail="ticket not found")


@app.post("/staff/tickets/{ticket_id}/close", response_model=StaffTicketRead)
def staff_close_ticket(
    ticket_id: int,
    body: CloseTicketRequest,
    staff_id: CurrentStaff,
    session: Annotated[Session, Depends(get_session)],
) -> SupportTicket:
    """Close an open ticket with a resolution the customer is shown. Only once."""
    existing_staff(session, staff_id)
    try:
        ticket = close_ticket(session, ticket_id, staff_id, body.resolution)
    except TicketNotFound:
        raise HTTPException(status_code=404, detail="ticket not found")
    except TicketAlreadyClosed:
        raise HTTPException(status_code=409, detail="ticket is already closed")
    session.commit()
    return ticket

