from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import schemas
from ..db import get_db
from ..deps import require_roles
from ..models import AuditLog, User, Voucher

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=list[schemas.AuditOut])
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    order_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    query = db.query(AuditLog)
    if order_id is not None:
        query = query.filter(AuditLog.voucher_id == order_id)
    rows = query.order_by(AuditLog.id.desc()).limit(limit).all()
    return _with_vouchers(db, rows)


def _with_vouchers(db: Session, rows: list[AuditLog]) -> list[schemas.AuditOut]:
    result: list[schemas.AuditOut] = []
    for row in rows:
        voucher_number = None
        party_name = None
        if row.voucher_id is not None:
            voucher = db.get(Voucher, row.voucher_id)
            if voucher is not None:
                voucher_number = voucher.voucher_number
                party_name = voucher.party_name
        result.append(
            schemas.AuditOut(
                id=row.id,
                user_id=row.user_id,
                voucher_id=row.voucher_id,
                voucher_number=voucher_number,
                party_name=party_name,
                action=row.action,
                before=row.before,
                after=row.after,
                device=row.device,
                created_at=row.created_at,
            )
        )
    return result
