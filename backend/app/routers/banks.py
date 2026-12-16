from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas
from ..db import get_db
from ..deps import get_current_user
from ..models import Bank, User

router = APIRouter(prefix="/banks", tags=["banks"])


@router.get("", response_model=list[schemas.BankOut])
def list_banks(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return db.query(Bank).order_by(Bank.name).all()
