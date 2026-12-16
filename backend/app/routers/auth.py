import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from .. import schemas
from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..security import (
    DUMMY_HASH,
    create_access_token,
    create_ws_ticket,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

# Brute-force throttle: 10 failed logins within 10 minutes locks the
# username for 5 minutes. In-memory is enough for this single-process
# backend; move to Redis if it ever scales out.
_MAX_FAILS = 10
_WINDOW_SECONDS = 600
_LOCK_SECONDS = 300
_attempts: dict[str, dict] = {}


def _key(request: Request, username: str) -> str:
    client = request.client.host if request.client else "unknown"
    return f"{client}:{username.strip().lower()}"


def _check_locked(key: str) -> None:
    rec = _attempts.get(key)
    if rec and rec["locked_until"] > time.monotonic():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed logins. Try again later.",
        )


def _record_failure(key: str) -> None:
    now = time.monotonic()
    rec = _attempts.get(key)
    if rec is None or now - rec["first"] > _WINDOW_SECONDS:
        rec = {"first": now, "count": 0, "locked_until": 0.0}
    rec["count"] += 1
    if rec["count"] >= _MAX_FAILS:
        rec["locked_until"] = now + _LOCK_SECONDS
    _attempts[key] = rec
    if len(_attempts) > 10000:
        for stale in [k for k, v in _attempts.items() if v["locked_until"] <= now and now - v["first"] > _WINDOW_SECONDS]:
            _attempts.pop(stale, None)


@router.post("/login", response_model=schemas.Token)
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    key = _key(request, form.username)
    _check_locked(key)
    if len(form.password.encode("utf-8")) > 72:
        _record_failure(key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    user = db.query(User).filter(User.username == form.username).first()
    # Always run a verify (dummy hash for unknown users) so response
    # timing does not reveal whether the username exists.
    password_ok = verify_password(
        form.password, user.hashed_password if user else DUMMY_HASH
    )
    if user is None or not password_ok:
        _record_failure(key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User disabled")
    _attempts.pop(key, None)
    return schemas.Token(
        access_token=create_access_token(user.username, user.token_version or 0)
    )


@router.get("/me", response_model=schemas.UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/change-password")
def change_password(
    body: schemas.PasswordChange,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.current_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is wrong")
    user.hashed_password = hash_password(body.new_password)
    user.token_version = (user.token_version or 0) + 1
    db.commit()
    return {"changed": True}


@router.post("/ws-ticket")
def ws_ticket(user: User = Depends(get_current_user)):
    return {"ticket": create_ws_ticket(user.username, user.token_version or 0)}
