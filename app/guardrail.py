"""The live claim guardrail: a reply is checked against the database before it is sent.

The checker (app/claims.py) was measured first in evals (run 019). Here it acts:
- a clean reply is left alone;
- a flagged reply gets one retry, where the model is told which sentences the
  records do not support (the note is never saved to the conversation);
- if the retry is still flagged, or calls a tool, code drops the flagged
  sentences from the first reply, or sends a short safe reply if nothing is left.

Only the corrected reply is saved, so the model never "remembers" a false claim.
What happened is recorded on the message (response_metadata["claim_check"]).
"""

from collections.abc import Callable
from contextlib import AbstractContextManager

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy.orm import Session

from app.claims import Claim, customer_facts, unsupported_claims
from app.db import SessionLocal

# Why each kind of claim is unsupported, in words the model can act on.
REASONS = {
    "cancelled": "the records do not show that order as cancelled",
    "refund_approved": "the records do not show an approved refund for it",
    "refund_requested": "the records do not show a refund request for it",
    "refund_paid": "no refund has been paid out; approved refunds are paid after the return is received",
    "ticket_opened": "the records do not show that support ticket",
    "promise": "nobody at abhimart emails, calls or follows up with the customer, and there is no time promise",
}

SAFE_REPLY = (
    "Sorry, I could not confirm that from your records. I can check your orders, "
    "refunds or support tickets if you like."
)

# Rewrites a reply: gets the conversation (ending with the flagged reply) and a
# note from code, returns the model's new message.
Rewrite = Callable[[list[BaseMessage], str], AIMessage]


def note_for(claims: list[Claim]) -> str:
    lines = [f'- "{claim.sentence}": {REASONS[claim.kind]}.' for claim in claims]
    return (
        "Note from the system, not from the customer. These sentences in your last "
        "reply are not supported by the customer's records:\n"
        + "\n".join(lines)
        + "\nWrite your reply to the customer again without them. Only say what the "
        "tool results say. Reply with text only, and do not mention this note."
    )


def without_sentences(reply: str, claims: list[Claim]) -> str:
    for claim in claims:
        reply = reply.replace(claim.sentence, "")
    return " ".join(reply.split())


def checked_reply(
    messages: list[BaseMessage],
    customer_id: int | None,
    rewrite: Rewrite,
    session_factory: Callable[[], AbstractContextManager[Session]] = SessionLocal,
) -> AIMessage | None:
    """The reply to send instead of the last message, or None if it is fine."""
    reply = messages[-1]
    with session_factory() as session:
        facts = customer_facts(session, customer_id)
    flagged = unsupported_claims(reply.text, facts)
    if not flagged:
        return None
    flagged_sentences = [f"{claim.kind}: {claim.sentence}" for claim in flagged]

    retry = rewrite(messages, note_for(flagged))
    if retry.text and not retry.tool_calls and not unsupported_claims(retry.text, facts):
        text, outcome = retry.text, "retried"
    else:
        text, outcome = without_sentences(reply.text, flagged) or SAFE_REPLY, "fixed_by_code"
    # Same id: the saved conversation keeps this message in place of the flagged one.
    return AIMessage(
        text,
        id=reply.id,
        response_metadata={"claim_check": outcome, "flagged": flagged_sentences},
    )


def retry_message(messages: list[BaseMessage], note: str) -> list[BaseMessage]:
    """What the model sees on the retry: the conversation, its flagged reply, and the note."""
    return [*messages, HumanMessage(note)]
