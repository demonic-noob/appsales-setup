import datetime as dt

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from .. import schemas
from ..db import SessionLocal, get_db
from ..deps import get_current_user
from ..models import Customer, Item, OutboxItem, User, Voucher, utcnow
from ..services import audit, sync as sync_service
from ..services.events import manager

router = APIRouter(prefix="/vouchers", tags=["vouchers"])


def _push_bg() -> None:
    db = SessionLocal()
    try:
        sync_service.push_outbox(db)
    finally:
        db.close()


def _compute_total(
    amount: float | None, lines: list[dict], vat_amount: float | None = None
) -> float:
    if lines:
        # Server-side authoritative total: recomputed from lines (+VAT),
        # never trusting a client-supplied amount for line vouchers.
        total = 0.0
        for line in lines:
            line_amount = line.get("amount")
            if line_amount is not None:
                total += float(line_amount)
            else:
                total += float(line.get("quantity", 0)) * float(line.get("rate", 0))
        return total + float(vat_amount or 0)
    return float(amount or 0)


def _salesman_keys(user: User) -> list[str]:
    keys = [user.username]
    if user.tally_salesman_name:
        keys.append(user.tally_salesman_name)
    return keys


def _salesman_can_access(db: Session, user: User, voucher: Voucher) -> bool:
    if user.role != "salesman":
        return True
    return voucher.created_by == user.id or voucher.source == "tally"


def _salesman_can_modify(user: User, voucher: Voucher) -> bool:
    # Read: any tally voucher. Modify (edit/cancel/delete): only your own
    # (or admin/manager) — prevents cross-salesman tampering.
    if user.role != "salesman":
        return True
    return voucher.created_by == user.id


@router.get("", response_model=list[schemas.VoucherOut])
def list_vouchers(
    voucher_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Voucher).filter(Voucher.status != "deleted")
    if user.role == "salesman":
        query = query.filter(
            (Voucher.created_by == user.id) | (Voucher.source == "tally")
        )
    if voucher_type:
        query = query.filter(Voucher.voucher_type == voucher_type)
    if status:
        query = query.filter(Voucher.status == status)
    return query.order_by(Voucher.date.desc(), Voucher.id.desc()).limit(2000).all()


@router.get("/{voucher_id}", response_model=schemas.VoucherOut)
def get_voucher(
    voucher_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    voucher = db.get(Voucher, voucher_id)
    if voucher is None or voucher.status == "deleted":
        raise HTTPException(status_code=404, detail="Voucher not found")
    if not _salesman_can_access(db, user, voucher):
        raise HTTPException(status_code=403, detail="Not allowed")
    return voucher


def _check_stock(db: Session, lines: list[dict]) -> None:
    for line in lines or []:
        name = line.get("item_name")
        qty = line.get("quantity")
        if not name or qty is None:
            continue
        item = db.query(Item).filter(Item.name == name).first()
        if item is None:
            continue
        try:
            qty_val = float(qty)
        except (TypeError, ValueError):
            continue
        if item.stock and item.stock > 0 and qty_val > item.stock:
            available = int(item.stock) if float(item.stock).is_integer() else item.stock
            raise HTTPException(
                status_code=422,
                detail=f"Only {available} left of {name}",
            )


@router.post("", response_model=schemas.VoucherOut, status_code=201)
def create_voucher(
    body: schemas.VoucherCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if idempotency_key:
        existing = (
            db.query(Voucher)
            .filter(Voucher.payload.like(f'%"{idempotency_key}"%'))
            .first()
        )
        if existing is not None:
            return existing
    payload = body.model_dump(mode="json")
    if idempotency_key:
        payload["idempotency_key"] = idempotency_key
    payload["created_by_name"] = user.full_name or user.username
    lines = payload.get("lines") or []
    total = _compute_total(body.amount, lines, body.vat_amount)

    if body.voucher_type == "receipt" and total <= 0:
        raise HTTPException(status_code=422, detail="Receipt requires a positive amount")
    _check_stock(db, lines)

    voucher = Voucher(
        voucher_type=body.voucher_type,
        voucher_number=body.voucher_number,
        date=body.date,
        party_name=body.party_name,
        amount=total,
        status="queued",
        source="local",
        payload=payload,
        created_by=user.id,
    )
    db.add(voucher)
    db.flush()
    if not voucher.voucher_number:
        voucher.voucher_number = f"APP-{voucher.id:05d}"
    payload["voucher_number"] = voucher.voucher_number

    db.add(
        OutboxItem(
            voucher_id=voucher.id,
            operation="create",
            payload=payload,
            status="pending",
        )
    )
    audit.log(db, user.id, "create", voucher.id, before=None, after=payload)
    db.commit()
    db.refresh(voucher)
    manager.broadcast("voucher.created", {"voucher_id": voucher.id})
    background_tasks.add_task(_push_bg)
    return voucher


@router.patch("/{voucher_id}", response_model=schemas.VoucherOut)
def update_voucher(
    voucher_id: int,
    body: schemas.VoucherUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    voucher = db.get(Voucher, voucher_id)
    if voucher is None or voucher.status == "deleted":
        raise HTTPException(status_code=404, detail="Voucher not found")
    if not _salesman_can_modify(user, voucher):
        raise HTTPException(status_code=403, detail="Not allowed")
    if voucher.status == "cancelled":
        raise HTTPException(status_code=400, detail="Voucher is cancelled")

    before = dict(voucher.payload or {})
    changes = body.model_dump(exclude_unset=True, mode="json")
    merged = {**before, **changes}
    if merged == before:
        # Unchanged payload (e.g. the app retrying an already-synced
        # voucher): return as-is instead of re-queueing a duplicate push.
        return voucher
    _check_stock(db, merged.get("lines") or [])
    lines = merged.get("lines") or []
    total = _compute_total(merged.get("amount"), lines, merged.get("vat_amount"))

    voucher.payload = merged
    voucher.voucher_type = merged.get("voucher_type", voucher.voucher_type)
    voucher.date = dt.date.fromisoformat(str(merged.get("date", voucher.date)))
    voucher.party_name = merged.get("party_name", voucher.party_name)
    voucher_number = merged.get("voucher_number") or voucher.voucher_number
    if not voucher_number:
        db.flush()
        voucher_number = f"APP-{voucher.id:05d}"
    merged["voucher_number"] = voucher_number
    voucher.voucher_number = voucher_number
    voucher.amount = total
    voucher.status = "queued"
    voucher.sync_error = None
    voucher.updated_at = utcnow()

    db.query(OutboxItem).filter(
        OutboxItem.voucher_id == voucher.id, OutboxItem.status == "pending"
    ).update({"status": "superseded"})
    db.add(
        OutboxItem(
            voucher_id=voucher.id,
            operation="alter" if voucher.tally_master_id else "create",
            payload=merged,
            status="pending",
        )
    )
    audit.log(db, user.id, "update", voucher.id, before=before, after=merged)
    db.commit()
    db.refresh(voucher)
    manager.broadcast("voucher.updated", {"voucher_id": voucher.id})
    background_tasks.add_task(_push_bg)
    return voucher


@router.post("/{voucher_id}/cancel", response_model=schemas.VoucherOut)
def cancel_voucher(
    voucher_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    voucher = db.get(Voucher, voucher_id)
    if voucher is None or voucher.status == "deleted":
        raise HTTPException(status_code=404, detail="Voucher not found")
    if not _salesman_can_modify(user, voucher):
        raise HTTPException(status_code=403, detail="Not allowed")
    if voucher.status == "cancelled":
        return voucher

    before = {"status": voucher.status, "payload": voucher.payload}
    if voucher.tally_master_id:
        voucher.status = "cancel_queued"
        db.add(
            OutboxItem(
                voucher_id=voucher.id,
                operation="cancel",
                payload={},
                status="pending",
            )
        )
    else:
        voucher.status = "cancelled"
    voucher.updated_at = utcnow()
    audit.log(db, user.id, "cancel", voucher.id, before=before, after={"status": voucher.status})
    db.commit()
    db.refresh(voucher)
    manager.broadcast("voucher.cancelled", {"voucher_id": voucher.id})
    background_tasks.add_task(_push_bg)
    return voucher


@router.delete("/{voucher_id}")
def delete_voucher(
    voucher_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    voucher = db.get(Voucher, voucher_id)
    if voucher is None or voucher.status == "deleted":
        raise HTTPException(status_code=404, detail="Voucher not found")
    if not _salesman_can_modify(user, voucher):
        raise HTTPException(status_code=403, detail="Not allowed")

    before = {"status": voucher.status, "payload": voucher.payload}
    voucher_id_int = voucher.id
    db.query(OutboxItem).filter(
        OutboxItem.voucher_id == voucher.id, OutboxItem.status == "pending"
    ).update({"status": "superseded"})

    if voucher.tally_master_id:
        voucher.status = "deleted"
        voucher.updated_at = utcnow()
        db.add(
            OutboxItem(
                voucher_id=voucher.id,
                operation="cancel",
                payload={},
                status="pending",
            )
        )
        audit.log(db, user.id, "delete", voucher.id, before=before, after={"status": "deleted"})
        db.commit()
        manager.broadcast("voucher.deleted", {"voucher_ids": [voucher_id_int]})
        background_tasks.add_task(_push_bg)
        return {"deleted": True, "id": voucher_id_int, "tally": "cancel queued"}

    audit.log(db, user.id, "delete", voucher.id, before=before, after=None)
    db.query(OutboxItem).filter(OutboxItem.voucher_id == voucher.id).delete()
    db.delete(voucher)
    db.commit()
    manager.broadcast("voucher.deleted", {"voucher_ids": [voucher_id_int]})
    return {"deleted": True, "id": voucher_id_int}
