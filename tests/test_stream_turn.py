"""stream_turn with the stand-in agent: no model calls, no data changes."""

from uuid import uuid4

import pytest

from app.chat import NothingToConfirm, stream_turn
from app.main import app
from app.models import Order
from app.schemas import ChatResponse

ASHA = 1001


@pytest.fixture
def stream(stand_in_graph):
    conversation = uuid4()
    return lambda **kwargs: list(
        stream_turn(stand_in_graph, ASHA, conversation, **kwargs)
    )


def test_text_is_streamed_then_the_full_reply(stream):
    *tokens, final = stream(message="hello")
    assert "".join(tokens) == "echo: hello"
    assert isinstance(final, ChatResponse)
    assert final.reply == "echo: hello"


def test_cancel_streams_no_tool_call_and_ends_with_the_question(stream, db):
    *tokens, final = stream(message="1046")
    assert tokens == []  # the tool call has no text, and tool results are not sent
    assert final.pending_action.order.id == 1046
    assert final.reply.startswith("Cancel order 1046")
    assert db.get(Order, 1046).status == "processing"


def test_confirm_holds_the_result_until_it_is_checked(stream, db):
    stream(message="1046")
    *tokens, final = stream(confirm=True)
    assert tokens == []  # an action turn: the reply comes only after the guardrail
    assert final.reply == "Order 1046 has been cancelled."
    assert final.pending_action is None
    assert db.get(Order, 1046).status == "cancelled"


def test_answer_with_nothing_waiting_is_refused(stream):
    with pytest.raises(NothingToConfirm):
        stream(confirm=True)


@pytest.fixture
def stand_in_app(stand_in_graph, monkeypatch):
    """The real /chat/stream route with the stand-in graph instead of Gemini."""
    monkeypatch.setattr(app.state, "graph", stand_in_graph, raising=False)


def test_stream_route_sends_token_then_done_events(client, asha, stand_in_app):
    response = client.post("/chat/stream", headers=asha, json={"message": "hello"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'event: token\ndata: "echo: hello"\n\n' in response.text
    assert "event: done\ndata: " in response.text


def test_stream_route_sends_an_error_event_with_nothing_waiting(client, asha, stand_in_app):
    body = {"confirm": True, "conversation_id": str(uuid4())}
    response = client.post("/chat/stream", headers=asha, json=body)
    assert "event: error\n" in response.text
    assert "event: done" not in response.text
