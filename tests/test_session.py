"""Cookie login for the web app. Each test gets its own client so the cookie
never leaks into the shared `client` used by the Bearer tests."""

import pytest
from fastapi.testclient import TestClient

from app.auth import SESSION_COOKIE
from app.main import app


@pytest.fixture
def browser() -> TestClient:
    # https, because a Secure cookie is never sent back over plain http
    return TestClient(app, base_url="https://testserver")


def log_in(browser: TestClient, email="asha@example.com", password="asha-dev-pass"):
    return browser.post("/auth/session", json={"email": email, "password": password})


def test_login_sets_a_cookie_javascript_cannot_read(browser):
    response = log_in(browser)
    assert response.status_code == 200
    assert response.json() == {
        "id": 1001,
        "name": "Asha Rao",
        "email": "asha@example.com",
    }
    assert "access_token" not in response.text
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    for flag in ("httponly", "secure", "samesite=strict", "path=/", "max-age=1800"):
        assert flag in cookie


def test_the_cookie_logs_requests_in(browser):
    log_in(browser)
    assert browser.get("/auth/me").json()["id"] == 1001
    ids = {order["id"] for order in browser.get("/orders").json()}
    assert ids == {1042, 1043, 1045, 1046, 1047}


def test_wrong_password_sets_no_cookie(browser):
    response = log_in(browser, password="wrong")
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_logout_deletes_the_cookie(browser):
    log_in(browser)
    assert browser.delete("/auth/session").status_code == 204
    assert browser.get("/auth/me").status_code == 401


def test_a_forged_cookie_is_rejected(browser):
    browser.cookies.set(SESSION_COOKIE, "not.a.real.token")
    assert browser.get("/auth/me").status_code == 401
