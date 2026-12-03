"""Conversation memory: LangGraph checkpoints stored in Postgres."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings


def thread_id_for(customer_id: int, conversation_id: UUID) -> str:
    """The checkpoint key for one customer's conversation.

    The customer ID comes from the login token, never from the request body, so a
    client can only ever reach its own conversations, even with another
    customer's conversation ID.
    """
    return f"customer-{customer_id}:{conversation_id}"


def psycopg_url(database_url: str) -> str:
    """SQLAlchemy's URL names the driver (postgresql+psycopg://); psycopg does not."""
    return database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@contextmanager
def postgres_checkpointer() -> Iterator[PostgresSaver]:
    """A checkpointer backed by a connection pool, so concurrent requests each get
    their own connection. setup() creates or upgrades LangGraph's own checkpoint
    tables and is safe to run on every start."""
    with ConnectionPool(
        psycopg_url(settings.database_url),
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    ) as pool:
        checkpointer = PostgresSaver(pool)
        checkpointer.setup()
        yield checkpointer
