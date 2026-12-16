from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import schemas
from ..db import get_db
from ..deps import require_roles
from ..models import User, Voucher
from ..security import hash_password

router = APIRouter(prefix="/users", tags=["users"])


def _clean_ledgers(names) -> list[str]:
    return list(
        dict.fromkeys(str(n).strip() for n in (names or []) if str(n).strip())
    )[:50]


@router.get("", response_model=list[schemas.UserOut])
def list_users(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    return db.query(User).order_by(User.username).all()


@router.post("", response_model=schemas.UserOut, status_code=201)
def create_user(
    body: schemas.UserCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    exists = db.query(User).filter(User.username == body.username).first()
    if exists is not None:
        raise HTTPException(status_code=400, detail="Username already exists")
    new_user = User(
        username=body.username,
        hashed_password=hash_password(body.password),
        full_name=body.full_name,
        role=body.role,
        tally_salesman_name=body.tally_salesman_name,
        sales_ledgers=(
            _clean_ledgers(body.sales_ledgers)
            if body.sales_ledgers is not None
            else None
        ),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@router.patch("/{user_id}", response_model=schemas.UserOut)
def update_user(
    user_id: int,
    body: schemas.UserUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == user.id and body.is_active is False:
        raise HTTPException(status_code=400, detail="You cannot deactivate yourself")
    changes = body.model_dump(exclude_unset=True)
    password = changes.pop("password", None)
    if "sales_ledgers" in changes:
        changes["sales_ledgers"] = _clean_ledgers(changes["sales_ledgers"])
    for field, value in changes.items():
        setattr(target, field, value)
    if password:
        target.hashed_password = hash_password(password)
    if password or changes.get("is_active") is False:
        # Revoke all existing tokens for this user.
        target.token_version = (target.token_version or 0) + 1
    db.commit()
    db.refresh(target)
    return target


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == user.id:
        raise HTTPException(status_code=400, detail="You cannot delete yourself")
    if target.role == "admin":
        active_admins = (
            db.query(User)
            .filter(User.role == "admin", User.is_active.is_(True))
            .count()
        )
        if active_admins <= 1:
            raise HTTPException(status_code=400, detail="Cannot delete the last admin")
    db.query(Voucher).filter(Voucher.created_by == target.id).update(
        {"created_by": None}, synchronize_session=False
    )
    username = target.username
    db.delete(target)
    db.commit()
    return {"deleted": True, "username": username}
