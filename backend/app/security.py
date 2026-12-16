import datetime as dt

import jwt
from jwt import PyJWTError as JWTError
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from .config import settings

# New hashes are Argon2id; legacy bcrypt hashes still verify when the
# optional bcrypt package is available (fresh installs may not have it).
_hashers = [Argon2Hasher()]
try:
    import bcrypt  # noqa: F401
    from pwdlib.hashers.bcrypt import BcryptHasher

    _hashers.append(BcryptHasher())
except Exception:
    pass
pwd_context = PasswordHash(tuple(_hashers))

# Verified against when the username does not exist, so login timing
# does not reveal which usernames are valid.
DUMMY_HASH = pwd_context.hash("dummy-password-for-timing-equalization")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except Exception:
        return False


def create_access_token(
    subject: str, token_version: int = 0, expires_minutes: int | None = None
) -> str:
    expire = dt.datetime.now(dt.timezone.utc) + dt.timedelta(
        minutes=expires_minutes or settings.access_token_expire_minutes
    )
    payload = {"sub": subject, "exp": expire, "tv": token_version}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_ws_ticket(subject: str, token_version: int = 0) -> str:
    """Short-lived (60s) ticket for the WebSocket handshake, so the
    long-lived access token never appears in URLs/logs."""
    expire = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=60)
    payload = {"sub": subject, "exp": expire, "tv": token_version, "purpose": "ws"}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_token_details(token: str) -> tuple[str, int]:
    payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    if payload.get("purpose") == "ws":
        raise JWTError("ws ticket cannot be used as an access token")
    subject = payload.get("sub")
    if not subject:
        raise JWTError("missing subject")
    try:
        version = int(payload.get("tv", 0))
    except (TypeError, ValueError):
        version = 0
    return subject, version


def decode_token(token: str) -> str:
    subject, _version = decode_token_details(token)
    return subject


def decode_ws_ticket(token: str) -> tuple[str, int]:
    payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    if payload.get("purpose") != "ws":
        raise JWTError("not a ws ticket")
    subject = payload.get("sub")
    if not subject:
        raise JWTError("missing subject")
    try:
        version = int(payload.get("tv", 0))
    except (TypeError, ValueError):
        version = 0
    return subject, version
