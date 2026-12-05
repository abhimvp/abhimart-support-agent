import os

os.environ["LANGSMITH_TRACING"] = "false"

from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from sqlalchemy.orm import Session

from app import tools as agent_tools
from app.db import engine, get_session
from app.main import app


@pytest.fixture(scope="session")
def client() -> TestClient:
    return TestClient(app)


def login(client: TestClient, email: str, password: str) -> dict[str, str]:
    response = client.post(
        "/auth/login", data={"username": email, "password": password}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture(scope="session")
def asha(client: TestClient) -> dict[str, str]:
    return login(client, "asha@example.com", "asha-dev-pass")


@pytest.fixture(scope="session")
def ben(client: TestClient) -> dict[str, str]:
    return login(client, "ben@example.com", "ben-dev-pass")


@pytest.fixture
def db():
    """A session whose changes are rolled back after the test, also used by the API.

    Commits inside the app only release a savepoint, so tests that cancel orders
    never change the seeded data.
    """
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    app.dependency_overrides[get_session] = lambda: session
    yield session
    app.dependency_overrides.pop(get_session, None)
    session.close()
    transaction.rollback()
    connection.close()


def stand_in_agent(state):
    """Replaces the model: a message that is an order number asks to cancel that
    order, "refund <order> <condition>" asks for a refund, any other message is
    echoed, and a tool result is repeated as the reply."""
    last = state["messages"][-1]
    if isinstance(last, ToolMessage):
        return {"messages": [AIMessage(last.content)]}
    if last.content.startswith("refund "):
        _, order_id, condition = last.content.split()
        call = {
            "name": "request_refund",
            "args": {"order_id": int(order_id), "condition": condition},
            "id": f"call-refund-{order_id}",
        }
        return {"messages": [AIMessage("", tool_calls=[call])]}
    if not last.content.isdigit():
        return {"messages": [AIMessage(f"echo: {last.content}")]}
    call = {"name": "cancel_order", "args": {"order_id": int(last.content)}, "id": f"call-{last.content}"}
    return {"messages": [AIMessage("", tool_calls=[call])]}


@pytest.fixture
def stand_in_graph(db, monkeypatch):
    """The real cancel and refund tools and confirmation flow with no model calls,
    writing to the rolled-back `db` session."""
    monkeypatch.setattr(agent_tools, "SessionLocal", lambda: nullcontext(db))
    return (
        StateGraph(MessagesState)
        .add_node("agent", stand_in_agent)
        .add_node(
            "tools", ToolNode([agent_tools.cancel_order, agent_tools.request_refund])
        )
        .add_edge(START, "agent")
        .add_conditional_edges("agent", tools_condition)
        .add_edge("tools", "agent")
        .compile(checkpointer=InMemorySaver())
    )
