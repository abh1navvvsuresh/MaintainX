"""Shared FastAPI dependencies: current user and role checks."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.security import Role, decode_access_token
from app.database.session import get_db
from app.models import User

DbSession = Annotated[Session, Depends(get_db)]


def _extract_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(get_settings().cookie_name)


def get_current_user(request: Request, db: DbSession) -> User:
    token = _extract_token(request)
    payload = decode_access_token(token) if token else None
    if not payload:
        raise AuthenticationError("Sign in to continue")
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise AuthenticationError("Account is unavailable")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: Role) -> Callable[[User], User]:
    allowed = {r.value for r in roles}

    def _check(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise PermissionDeniedError("Your role does not allow this action")
        return user

    return _check
