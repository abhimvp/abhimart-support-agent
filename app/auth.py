from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyCookie, OAuth2PasswordBearer
from pwdlib import PasswordHash

from app.config import settings

ALGORITHM = "HS256"

password_hash = PasswordHash.recommended()
DUMMY_HASH = password_hash.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    return password_hash.verify(password, hashed or DUMMY_HASH) and hashed is not None


Role = Literal["customer", "staff"]


def create_access_token(subject_id: int, role: Role = "customer") -> str:
    """A signed token for a customer or a staff member. The role is part of the
    signed payload, so a staff id can never be used as a customer id, or the
    other way round: customer 1 and staff member 1 get different tokens."""
    expires = datetime.now(timezone.utc) + timedelta(
        minutes=settings.jwt_expire_minutes
    )
    return jwt.encode(
        {"sub": str(subject_id), "role": role, "exp": expires},
        settings.jwt_secret.get_secret_value(),
        algorithm=ALGORITHM,
    )


def decode_access_token(token: str) -> tuple[Role, int]:
    payload = jwt.decode(
        token, settings.jwt_secret.get_secret_value(), algorithms=[ALGORITHM]
    )
    # Tokens from before roles existed were only ever given to customers.
    role = payload.get("role", "customer")
    if role not in ("customer", "staff"):
        raise jwt.InvalidTokenError("unknown role")
    return role, int(payload["sub"])


SESSION_COOKIE = "abhimart_session"
# Staff get their own cookie, so a browser logged in as both keeps them apart, and
# each route reads only the cookie for its role.
STAFF_SESSION_COOKIE = "abhimart_staff_session"

# auto_error=False: a missing token is not an error yet, because the other one may be there.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)
cookie_scheme = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)
staff_cookie_scheme = APIKeyCookie(
    name=STAFF_SESSION_COOKIE, scheme_name="StaffCookie", auto_error=False
)
# A second login in /docs, for the staff routes.
staff_oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="staff/login", scheme_name="StaffLogin", auto_error=False
)


def subject_for_role(token: str | None, role: Role) -> int:
    """The id in a valid token for this role. 401 when there is no valid token,
    403 when the token is valid but for the other role."""
    try:
        if token is None:
            raise jwt.InvalidTokenError("no token")
        token_role, subject_id = decode_access_token(token)
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if token_role != role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This needs a {role} account",
        )
    return subject_id


def get_current_customer_id(
    bearer: Annotated[str | None, Depends(oauth2_scheme)],
    cookie: Annotated[str | None, Depends(cookie_scheme)],
) -> int:
    """The customer from the Bearer header (API clients, /docs) or the session
    cookie (the web app). Staff tokens are refused."""
    return subject_for_role(bearer or cookie, "customer")


def get_current_staff_id(
    bearer: Annotated[str | None, Depends(staff_oauth2_scheme)],
    cookie: Annotated[str | None, Depends(staff_cookie_scheme)],
) -> int:
    """The staff member from the Bearer header (API clients, /docs) or the staff
    session cookie (the web app's staff screen). Customer tokens are refused."""
    return subject_for_role(bearer or cookie, "staff")


CurrentCustomer = Annotated[int, Depends(get_current_customer_id)]
CurrentStaff = Annotated[int, Depends(get_current_staff_id)]
