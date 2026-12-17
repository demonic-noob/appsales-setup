from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import SalesLedger, User


def _clean(names) -> list[str]:
    return list(
        dict.fromkeys(
            str(name).strip() for name in (names or []) if str(name).strip()
        )
    )


def all_sales_ledgers(db: Session) -> list[str]:
    """Every sales ledger known from Tally (plus the configured default)."""
    names = [
        name for (name,) in db.query(SalesLedger.name).order_by(SalesLedger.name).all()
    ]
    default = (settings.tally_sales_ledger or "").strip()
    if default and default not in names:
        names.insert(0, default)
    return names


def effective_sales_ledgers(db: Session, user: User) -> list[str]:
    """Ledgers the account may bill on: admins get all, others their
    assigned ones (falling back to the default when none are assigned)."""
    if user.role == "admin":
        return all_sales_ledgers(db)
    assigned = _clean(user.sales_ledgers)
    if assigned:
        return assigned
    default = (settings.tally_sales_ledger or "").strip()
    return [default] if default else all_sales_ledgers(db)


def resolve_sales_ledger(db: Session, user: User, requested: str | None) -> str | None:
    """Validate a requested ledger and auto-pick when exactly one is available."""
    options = effective_sales_ledgers(db, user)
    if requested and str(requested).strip():
        wanted = str(requested).strip()
        if wanted not in options:
            raise HTTPException(
                status_code=403,
                detail="You are not allowed to use this sales ledger",
            )
        return wanted
    if len(options) == 1:
        return options[0]
    # Several available and none chosen: fall back to the first allowed
    # one (never the global default, which may not be assigned to them).
    return options[0] if options else None
