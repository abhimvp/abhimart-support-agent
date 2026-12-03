import os

os.environ["LANGSMITH_TRACING"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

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
