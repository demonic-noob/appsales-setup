from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import schemas
from ..config import settings
from ..db import get_db
from ..deps import get_current_user
from ..models import Customer, User
from ..services.tally import TallyClient

def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


router = APIRouter(prefix="/customers", tags=["customers"])


def _salesman_keys(user: User) -> list[str]:
    keys = [user.username]
    if user.tally_salesman_name:
        keys.append(user.tally_salesman_name)
    return keys


def _visible(user: User, customer: Customer) -> bool:
    # Salesmen have full customer access (per-client assignment is
    # informational only and does not restrict visibility).
    return True


@router.get("", response_model=list[schemas.CustomerOut])
def list_customers(
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Customer)
    if q:
        query = query.filter(Customer.name.ilike(f"%{_escape_like(q)}%", escape="\\"))
    return query.order_by(Customer.name).limit(5000).all()


@router.get("/{customer_id}", response_model=schemas.CustomerOut)
def get_customer(
    customer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    customer = db.get(Customer, customer_id)
    if customer is None or not _visible(user, customer):
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


@router.patch("/{customer_id}", response_model=schemas.CustomerOut)
def update_customer(
    customer_id: int,
    body: schemas.CustomerAssign,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    changes = body.model_dump(exclude_unset=True)
    restricted = {"salesman", "name", "gstin"} & set(changes)
    if restricted and user.role not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    for field, value in changes.items():
        if field == "salesman":
            text = (value or "").strip()
            customer.salesman = text or None
        elif field == "name":
            text = (value or "").strip()
            if text:
                customer.name = text
        else:
            setattr(customer, field, (value or "").strip() or None)
    db.commit()
    db.refresh(customer)
    # Best-effort: mirror detail edits back to the Tally ledger master.
    if settings.tally_enabled and customer.tally_guid:
        try:
            TallyClient().alter_ledger(
                customer.name,
                customer.parent_group or "Sundry Debtors",
                customer.tally_guid,
                {
                    "gstin": customer.gstin,
                    "address": customer.address,
                    "phone": customer.phone,
                    "email": customer.email,
                    "contact_person": customer.contact_person,
                },
            )
        except Exception:
            pass
    return customer
