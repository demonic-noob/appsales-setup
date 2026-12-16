from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..services.sales_ledgers import effective_sales_ledgers

router = APIRouter(prefix="/sales-ledgers", tags=["sales-ledgers"])


@router.get("", response_model=list[str])
def list_sales_ledgers(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Sales ledgers this account can bill on (admins: all of them)."""
    return effective_sales_ledgers(db, user)
