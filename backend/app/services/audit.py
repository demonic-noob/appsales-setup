import datetime as dt

from sqlalchemy.orm import Session

from ..models import AuditLog


def log(
    db: Session,
    user_id: int | None,
    action: str,
    voucher_id: int | None = None,
    before: dict | None = None,
    after: dict | None = None,
    device: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user_id,
        voucher_id=voucher_id,
        action=action,
        before=before,
        after=after,
        device=device,
    )
    db.add(entry)
    return entry
