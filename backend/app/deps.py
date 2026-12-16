from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from .security import JWTError
from sqlalchemy.orm import Session

from .db import get_db
from .models import User
from .security import decode_token_details

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        username, version = decode_token_details(token)
    except JWTError:
        raise credentials_error
    user = db.query(User).filter(User.username == username).first()
    if user is None or not user.is_active or (user.token_version or 0) != version:
        raise credentials_error
    return user


def require_roles(*roles: str):
    if not roles:
        raise RuntimeError("require_roles() needs at least one role (fail-closed)")

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
            )
        return user

    return dependency
