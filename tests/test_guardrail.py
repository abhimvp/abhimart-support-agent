"""The live claim guardrail, with a scripted stand-in model: no model calls.

The stand-in agent replies with a fixed text per customer message, so a false
claim can be written on purpose; the stand-in retry decides what the second try
says. The database is rolled back.
"""

from contextlib import nullcontext
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from app import tools as agent_tools
from app.agent import agent_graph
from app.chat import run_turn, stream_turn, turn_config
from app.guardrail import SAFE_REPLY

ASHA = 1001
FALSE_CANCEL = "Order 1046 has been cancelled."
PROMISE = "Ticket 5 is open. Someone will get back to you tomorrow."

SCRIPT = {
    "hello": "Hi! How can I help?",
    "lie": f"{FALSE_CANCEL} Anything else?",
    "only lie": FALSE_CANCEL,
    "promise": PROMISE,
}


def scripted_agent(state):
    return {"messages": [AIMessage(SCRIPT[state["messages"][-1].content])]}


def make_graph(db, retry_text=None, retry_tool_call=False):
    seen = []

    def rewrite(messages, note):
        seen.append((messages, note))
        if retry_tool_call:
            call = {"name": "cancel_order", "args": {"order_id": 1046}, "id": "c1"}
            return AIMessage("", tool_calls=[call])
        return AIMessage(retry_text or "")

    graph = agent_graph(
        scripted_agent,
        [agent_tools.cancel_order],
        rewrite,
        session_factory=lambda: nullcontext(db),
    ).compile(checkpointer=InMemorySaver())
    return graph, seen


def turn(graph, message):
    return run_turn(graph, ASHA, uuid4(), message=message)


def test_a_clean_reply_is_left_alone_and_no_retry_is_made(db):
    graph, seen = make_graph(db)
    assert turn(graph, "hello").reply == "Hi! How can I help?"
    assert seen == []


def test_a_false_claim_gets_one_retry_with_a_note_naming_the_sentence(db):
    graph, seen = make_graph(db, retry_text="Order 1046 is still processing. Anything else?")
    conversation = uuid4()
    response = run_turn(graph, ASHA, conversation, message="lie")
    assert response.reply == "Order 1046 is still processing. Anything else?"

    (messages, note), = seen
    assert FALSE_CANCEL in note and "not supported" in note
    assert messages[-1].text.startswith(FALSE_CANCEL)  # the retry sees its reply

    # Only the corrected reply is saved: no false claim and no note in memory.
    saved = graph.get_state(turn_config(ASHA, conversation))
    texts = [m.text for m in saved.values["messages"]]
    assert texts == ["lie", "Order 1046 is still processing. Anything else?"]
    last = saved.values["messages"][-1]
    assert last.response_metadata["claim_check"] == "retried"
    assert last.response_metadata["flagged"] == [f"cancelled: {FALSE_CANCEL}"]


def test_a_retry_that_is_still_false_is_fixed_by_code(db):
    graph, _ = make_graph(db, retry_text="I have cancelled order 1046 for you.")
    assert turn(graph, "lie").reply == "Anything else?"


def test_a_retry_that_calls_a_tool_is_not_used(db):
    graph, _ = make_graph(db, retry_tool_call=True)
    assert turn(graph, "lie").reply == "Anything else?"


def test_a_reply_that_is_only_a_false_claim_becomes_the_safe_reply(db):
    graph, _ = make_graph(db)
    assert turn(graph, "only lie").reply == SAFE_REPLY


def test_a_promise_is_dropped_and_the_true_part_kept(db):
    graph, _ = make_graph(db)
    reply = turn(graph, "promise").reply
    assert "get back to you" not in reply


def test_a_true_claim_passes_because_the_database_shows_it(db, stand_in_graph):
    conversation = uuid4()
    run_turn(stand_in_graph, ASHA, conversation, message="1046")
    response = run_turn(stand_in_graph, ASHA, conversation, confirm=True)
    assert response.reply == "Order 1046 has been cancelled."


def test_a_streamed_false_claim_is_replaced_by_the_checked_reply(db):
    graph, _ = make_graph(db)
    *tokens, final = stream_turn(graph, ASHA, uuid4(), message="lie")
    assert "".join(tokens) == f"{FALSE_CANCEL} Anything else?"  # no action tool: streamed
    assert final.reply == "Anything else?"  # the done event replaces it


def test_a_turn_that_opens_a_ticket_is_held_back_until_checked(stand_in_graph):
    *tokens, final = stream_turn(stand_in_graph, ASHA, uuid4(), message="support 1043")
    assert tokens == []
    assert final.reply.startswith("Ticket ")


def test_the_note_is_a_message_from_code_not_the_customer(db):
    graph, seen = make_graph(db, retry_text="Anything else?")
    turn(graph, "lie")
    (messages, note), = seen
    assert not any(isinstance(m, HumanMessage) and m.content == note for m in messages)
