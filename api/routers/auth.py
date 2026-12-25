"""Login, the user's own account, and user management. Who may call what is decided in api/auth.py, not here."""

import sqlite3

from fastapi import APIRouter, Depends, Request, Response

from api.access import cookie_is_secure, cookie_name
from api.deps import get_db
from api.schemas.auth import AccountUpdate, LoginIn, MeOut, OneTimePasswordOut, PasswordChange, UserCreate, UserOut, UserUpdate
from db import sessions, users

router = APIRouter(tags=["users"])


def _address(request: Request) -> str:
    """The visitor's address: behind nginx uvicorn has already replaced the proxy's own by the X-Forwarded-For one."""
    return request.client.host if request.client else "unknown"


def _token(request: Request) -> str:
    return request.cookies[cookie_name(request)]


def _me(conn: sqlite3.Connection, user_id: int, token: str) -> MeOut:
    user = users.get_user(conn, user_id)
    return MeOut(
        user=UserOut.model_validate(user),
        permissions=sorted(users.ROLES.get(user["role"], ())),
        csrf_token=sessions.csrf_token(token),
    )


@router.post("/auth/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)) -> MeOut:
    """Open a session (the cookie). 401 LOGIN_FAILED never says what was wrong; 429 LOGIN_LOCKED after too many tries."""
    token = sessions.login(conn, body.username, body.password, _address(request))
    old = request.cookies.get(cookie_name(request))
    if old:
        sessions.logout(conn, old)  # whoever was logged in here before
    response.set_cookie(
        cookie_name(request), token, max_age=sessions.MAX_SECONDS, path="/", httponly=True, samesite="strict",
        secure=cookie_is_secure(request),
    )
    return _me(conn, sessions.session_user(conn, token)["id"], token)


@router.get("/auth/me", response_model=MeOut)
def read_me(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> MeOut:
    """Who is logged in. Without a session 401 AUTH_REQUIRED (`no_users`: nobody can log in yet)."""
    return _me(conn, request.state.user["id"], _token(request))


@router.patch("/auth/me", response_model=MeOut)
def update_me(body: AccountUpdate, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> MeOut:
    users.update_user(conn, request.state.user["id"], mobile=body.mobile)
    return _me(conn, request.state.user["id"], _token(request))


@router.post("/auth/password", response_model=MeOut)
def change_password(body: PasswordChange, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> MeOut:
    """Change the own password. This session stays, every other one of the user ends."""
    user_id, token = request.state.user["id"], _token(request)
    sessions.change_password(conn, user_id, body.current_password, body.new_password, token, _address(request))
    return _me(conn, user_id, token)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)) -> None:
    sessions.logout(conn, _token(request))
    response.delete_cookie(cookie_name(request), path="/", httponly=True, samesite="strict", secure=cookie_is_secure(request))


@router.get("/users", response_model=list[UserOut])
def read_users(conn: sqlite3.Connection = Depends(get_db)) -> list[UserOut]:
    return [UserOut.model_validate(u) for u in users.list_users(conn)]


@router.post("/users", response_model=OneTimePasswordOut, status_code=201)
def create_user(body: UserCreate, conn: sqlite3.Connection = Depends(get_db)) -> OneTimePasswordOut:
    user_id, password = users.add_user(conn, body.username, body.display_name, body.role, body.mobile)
    return _one_time(conn, user_id, password)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, conn: sqlite3.Connection = Depends(get_db)) -> UserOut:
    """Name, role, mobile, active or not. 409 LAST_MANAGER for the last active manager."""
    changes = body.model_dump(exclude_unset=True)
    # only a mobile can be cleared; null for another field means "not sent"
    users.update_user(conn, user_id, **{k: v for k, v in changes.items() if v is not None or k == "mobile"})
    return UserOut.model_validate(users.get_user(conn, user_id))


@router.post("/users/{user_id}/reset-password", response_model=OneTimePasswordOut)
def reset_password(user_id: int, conn: sqlite3.Connection = Depends(get_db)) -> OneTimePasswordOut:
    """A new one-time password; every session of the user ends."""
    return _one_time(conn, user_id, users.reset_password(conn, user_id))


def _one_time(conn: sqlite3.Connection, user_id: int, password: str) -> OneTimePasswordOut:
    return OneTimePasswordOut(
        user=UserOut.model_validate(users.get_user(conn, user_id)), one_time_password=password, valid_days=users.ONE_TIME_DAYS
    )
