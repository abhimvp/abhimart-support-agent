"""Cookie login for the web app. Each test gets its own client so the cookie
never leaks into the shared `client` used by the Bearer tests."""

import pytest
from fastapi.testclient import TestClient

from app.auth import SESSION_COOKIE, STAFF_SESSION_COOKIE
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


def staff_log_in(browser: TestClient, password="sam-staff-pass"):
    return browser.post(
        "/staff/session", json={"email": "sam@staff.example.com", "password": password}
    )


def test_staff_login_sets_its_own_cookie(browser):
    response = staff_log_in(browser)
    assert response.status_code == 200
    assert response.json()["name"] == "Sam Lee"
    assert "access_token" not in response.text
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith(f"{STAFF_SESSION_COOKIE}=")
    for flag in ("httponly", "secure", "samesite=strict", "path=/"):
        assert flag in cookie
    assert browser.get("/staff/me").json()["name"] == "Sam Lee"
    assert browser.get("/staff/refunds").status_code == 200


def test_the_staff_cookie_does_not_log_in_as_a_customer(browser):
    staff_log_in(browser)
    assert browser.get("/orders").status_code == 401  # no customer cookie at all


def test_a_browser_logged_in_as_both_keeps_them_apart(browser):
    log_in(browser)
    staff_log_in(browser)
    assert browser.get("/auth/me").json()["name"] == "Asha Rao"
    assert browser.get("/staff/me").json()["name"] == "Sam Lee"
    browser.delete("/staff/session")
    assert browser.get("/staff/me").status_code == 401
    assert browser.get("/auth/me").status_code == 200  # the customer stays logged in


def test_customer_credentials_do_not_open_a_staff_session(browser):
    response = browser.post(
        "/staff/session", json={"email": "asha@example.com", "password": "asha-dev-pass"}
    )
    assert response.status_code == 401
    assert "set-cookie" not in response.headers

