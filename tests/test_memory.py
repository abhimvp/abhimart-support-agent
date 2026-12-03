"""Conversation memory in Postgres, checked with a stand-in graph so no model is called."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import START, MessagesState, StateGraph

from app.memory import postgres_checkpointer, psycopg_url, thread_id_for


def echo(state: MessagesState) -> dict:
    """Replies with how many messages it can see, so memory shows up in the reply."""
    return {"messages": [AIMessage(f"I can see {len(state['messages'])} messages")]}


@pytest.fixture(scope="module")
def chat():
    with postgres_checkpointer() as checkpointer:
        graph = (
            StateGraph(MessagesState)
            .add_node("echo", echo)
            .add_edge(START, "echo")
            .compile(checkpointer=checkpointer)
        )
        used = []

        def send(customer_id: int, conversation_id, text: str) -> str:
            thread_id = thread_id_for(customer_id, conversation_id)
            used.append(thread_id)
            result = graph.invoke(
                {"messages": [HumanMessage(text)]},
                {"configurable": {"thread_id": thread_id}},
            )
            return result["messages"][-1].text

        yield send
        for thread_id in used:
            checkpointer.delete_thread(thread_id)


def test_a_conversation_remembers_earlier_messages(chat):
    conversation = uuid4()
    assert chat(1001, conversation, "Please cancel order 1046.") == "I can see 1 messages"
    assert chat(1001, conversation, "Yes, cancel it.") == "I can see 3 messages"


def test_a_new_conversation_starts_empty(chat):
    chat(1001, uuid4(), "hello")
    assert chat(1001, uuid4(), "hello") == "I can see 1 messages"


def test_another_customer_cannot_continue_the_conversation(chat):
    conversation = uuid4()
    chat(1001, conversation, "Please cancel order 1046.")
    assert chat(1002, conversation, "Yes, cancel it.") == "I can see 1 messages"


def test_psycopg_url_drops_the_sqlalchemy_driver_name():
    url = "postgresql+psycopg://user:pass@localhost:5433/abhimart"
    assert psycopg_url(url) == "postgresql://user:pass@localhost:5433/abhimart"
