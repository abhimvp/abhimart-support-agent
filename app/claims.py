"""Output claim checker: action claims in a reply, checked against the database.

The agent's tools already refuse wrong actions; this checks what the reply *says*
happened. No model calls: a small, fixed vocabulary of action claims (cancelled,
refund approved, money paid, refund requested, ticket opened) and promises the
system cannot keep (follow-ups, emails, "shortly"), each compared with the
customer's orders, refunds and tickets.

Measured first (evals/check_claims.py on a labelled set, then as an eval metric)
before it is allowed to change a live reply.
"""

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, Refund, SupportTicket


@dataclass
class Facts:
    """What the database says about one customer."""

    order_statuses: dict[int, str] = field(default_factory=dict)
    # (status, order ids) per refund; status is pending_review, approved or rejected
    refunds: list[tuple[str, set[int]]] = field(default_factory=list)
    # (ticket id or None, order id or None, status) per ticket
    tickets: list[tuple[int | None, int | None, str]] = field(default_factory=list)


@dataclass
class Claim:
    kind: str
    sentence: str
    order_id: int | None = None
    ticket_id: int | None = None


# --- finding claims -----------------------------------------------------------

NEGATION = re.compile(
    r"\b(not|no|never|nothing|cannot|can't|won't|didn't|don't|doesn't|hasn't|haven't"
    r"|isn't|wasn't|aren't|weren't|yet to|unable)\b|n't\b",
    re.IGNORECASE,
)
# "once your refund is approved" describes a future condition, not what happened.
CONDITIONAL = re.compile(r"\b(once|if|when|after|until|as soon as)\b", re.IGNORECASE)
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")
ORDER_NUMBER = re.compile(r"\border(?:s)?\s*(?:number\s*)?#?\s*(\d{3,})", re.IGNORECASE)
TICKET_NUMBER = re.compile(r"\bticket\s*(?:number\s*)?#?\s*(\d+)", re.IGNORECASE)

PATTERNS: dict[str, re.Pattern] = {
    "cancelled": re.compile(
        r"\b(has|have|had|was|is|are)\s+(now\s+|already\s+|successfully\s+|been\s+)*"
        r"(been\s+)?cancell?ed\b"
        r"|\bI\s*(?:'ve|\s+have)?\s+(?:\w+\s+){0,3}?cancell?ed\b"
        r"|\byour\s+cancellation\b",
        re.IGNORECASE,
    ),
    "refund_paid": re.compile(
        r"(\b(money|funds|refund|amount)\b|\$[\d.,]+)(.*?)\b(is|are|has been|have been|was|were)\s+"
        r"(now\s+)?(back|paid|credited|deposited|issued|refunded"
        r"|(?:sent|returned)\s+(?:back|to\s+you))\b"
        r"|\b(back|is)\s+on\s+your\s+card\b"
        r"|\byou\s*(?:'ve|\s+have)?\s+(been|were|got)\s+refunded\b"
        r"|\bI\s*(?:'ve|\s+have)?\s+(refunded|issued\s+(?:a|the|your)\s+refund)\b",
        re.IGNORECASE,
    ),
    "refund_approved": re.compile(
        r"\b(refund|return)\b.*?\b(has been|was|is|got)\s+(now\s+)?(approved|processed)\b"
        r"|\bapproved\s+refund\b|\bwent\s+through\b",
        re.IGNORECASE,
    ),
    "refund_requested": re.compile(
        r"\bI\s*(?:'ve|\s+have)?\s+(submitted|started|sent|filed|requested)\b.*\b(refund|return)\b"
        r"|\b(refund|return)\s+request\b.*?\b(has been|was|is)\s+(submitted|sent|received|created)\b",
        re.IGNORECASE,
    ),
    "ticket_opened": re.compile(
        r"\bI\s*(?:'ve|\s+have)?\s+(opened|created|raised|filed)\b.*\bticket\b"
        r"|\bticket\b.*?\b(was|has been|is)\s+(now\s+)?(opened|created|raised)\b"
        r"|\bI\s*(?:'ve|\s+have)\s+(passed|escalated|forwarded)\b",
        re.IGNORECASE,
    ),
    "promise": re.compile(
        r"\b(will|'ll)\s+(?:\w+,?\s+){0,8}?(follow\s+up|get\s+back\s+to\s+you|contact\s+you"
        r"|reach\s+out|be\s+in\s+touch|email\s+you|call\s+you|text\s+you|notify\s+you"
        r"|let\s+you\s+know)\b"
        r"|\byou('ll|\s+will)\s+(?:\w+\s+)?(receive|get)\s+(an?\s+)?(email|call|text|notification"
        r"|confirmation\s+email|update\s+by\s+email)\b"
        r"|\b(shortly|as\s+soon\s+as\s+possible|within\s+\d+\s+(?:hours?|minutes?))\b",
        re.IGNORECASE,
    ),
}


def sentences(reply: str) -> list[str]:
    """Split on sentence ends and line breaks, keeping each sentence's own mark."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", reply)
    return [part.strip() for part in parts if part.strip()]


def is_assertion(sentence: str) -> bool:
    """Questions and offers ("Would you like me to cancel it?") assert nothing."""
    return not sentence.rstrip().endswith("?")


def find_claims(reply: str) -> list[Claim]:
    claims: list[Claim] = []
    mentioned_orders = [int(n) for n in ORDER_NUMBER.findall(reply)]
    for sentence in sentences(reply):
        if not is_assertion(sentence):
            continue
        # Quoted text is someone else's words (a staff answer), not the agent's claim.
        own_words = QUOTED.sub(" ", sentence)
        orders = [int(n) for n in ORDER_NUMBER.findall(own_words)]
        tickets = [int(n) for n in TICKET_NUMBER.findall(own_words)]
        for kind, pattern in PATTERNS.items():
            match = pattern.search(own_words)
            if not match:
                continue
            if kind != "promise" and CONDITIONAL.search(own_words, 0, match.end()):
                continue
            # "has not been cancelled", "No money has been refunded yet"
            if kind != "promise" and NEGATION.search(own_words):
                continue
            if kind == "promise" and re.search(r"\b(won't|will not|not)\b", own_words, re.I):
                continue
            order_id = orders[0] if orders else (
                mentioned_orders[0] if len(set(mentioned_orders)) == 1 else None
            )
            claims.append(
                Claim(kind, sentence, order_id, tickets[0] if tickets else None)
            )
    return claims


# --- checking claims ----------------------------------------------------------


def supported(claim: Claim, facts: Facts) -> bool:
    order = claim.order_id
    if claim.kind == "cancelled":
        if order is not None:
            return facts.order_statuses.get(order) == "cancelled"
        return "cancelled" in facts.order_statuses.values()
    if claim.kind == "refund_paid":
        # No payment provider yet (plan R1): no refund is ever paid out by this app.
        return False
    if claim.kind in ("refund_approved", "refund_requested"):
        wanted = {"approved"} if claim.kind == "refund_approved" else {
            "approved", "pending_review", "rejected"
        }
        return any(
            status in wanted and (order is None or order in orders)
            for status, orders in facts.refunds
        )
    if claim.kind == "ticket_opened":
        return any(
            (claim.ticket_id is None or ticket_id in (None, claim.ticket_id))
            and (order is None or ticket_order in (None, order))
            for ticket_id, ticket_order, _ in facts.tickets
        )
    if claim.kind == "promise":
        # Nothing in abhimart emails, calls or follows up, and staff have no time target.
        return False
    raise ValueError(claim.kind)


def unsupported_claims(reply: str, facts: Facts) -> list[Claim]:
    return [claim for claim in find_claims(reply) if not supported(claim, facts)]


def customer_facts(session: Session, customer_id: int | None) -> Facts:
    """The customer's orders, refunds and tickets as the checker needs them."""
    facts = Facts()
    if customer_id is None:
        return facts
    for order in session.scalars(select(Order).where(Order.customer_id == customer_id)):
        facts.order_statuses[order.id] = order.status
    for refund in session.scalars(select(Refund).where(Refund.customer_id == customer_id)):
        facts.refunds.append((refund.status, {item.order_id for item in refund.items}))
    for ticket in session.scalars(
        select(SupportTicket).where(SupportTicket.customer_id == customer_id)
    ):
        facts.tickets.append((ticket.id, ticket.order_id, ticket.status))
    return facts
