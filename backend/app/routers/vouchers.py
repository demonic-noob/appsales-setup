import datetime as dt

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .. import schemas
from ..db import get_db
from ..deps import get_current_user
from ..models import Customer, Item, OutboxItem, User, Voucher, utcnow
from ..services import audit
from ..services.events import manager
from ..services.sales_ledgers import resolve_sales_ledger

router = APIRouter(prefix="/vouchers", tags=["vouchers"])


def _device(request: Request) -> str:
    ip = request.client.host if request.client else "?"
    ua = (request.headers.get("user-agent") or "")[:80]
    return f"{ip} {ua}".strip()[:128]


def _normalize_lines(lines: list[dict]) -> list[dict]:
    """Overwrite every line amount with qty*rate (client amounts are
    never trusted for accounting totals)."""
    normalized = []
    for line in lines or []:
        entry = dict(line)
        entry["amount"] = float(entry.get("quantity", 0) or 0) * float(
            entry.get("rate", 0) or 0
        )
        normalized.append(entry)
    return normalized


def _compute_total(
    amount: float | None,
    lines: list[dict],
    vat_amount: float | None = None,
    vat_rate: float | None = None,
) -> float:
    if lines:
        # Server-side authoritative total: qty*rate per line (+VAT),
        # never trusting client-supplied line amounts or voucher amount.
        subtotal = sum(
            float(line.get("quantity", 0) or 0) * float(line.get("rate", 0) or 0)
            for line in lines
        )
        if vat_rate is not None:
            vat = round(subtotal * float(vat_rate) / 100.0, 2)
        else:
            vat = float(vat_amount or 0)
        return subtotal + vat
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
    request: Request,
    body: schemas.VoucherCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if idempotency_key:
        import re as _re

        if not _re.fullmatch(r"[A-Za-z0-9-]{8,128}", idempotency_key):
            raise HTTPException(status_code=400, detail="Invalid Idempotency-Key")
        # Exact JSON-field match, scoped to the requesting user (never a
        # substring scan: a key appearing in narration must not collide).
        from sqlalchemy import func as _func

        _dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
        if _dialect == "postgresql":
            _cond = Voucher.payload["idempotency_key"].astext == idempotency_key
        else:
            _cond = _func.json_extract(Voucher.payload, "$.idempotency_key") == idempotency_key
        existing = (
            db.query(Voucher)
            .filter(Voucher.created_by == user.id, _cond)
            .first()
        )
        if existing is not None:
            return existing
    payload = body.model_dump(mode="json")
    if idempotency_key:
        payload["idempotency_key"] = idempotency_key
    payload["created_by_name"] = user.full_name or user.username
    lines = _normalize_lines(payload.get("lines") or [])
    payload["lines"] = lines
    if body.voucher_type in ("sales_invoice", "sales_order"):
        # Auto-picks the only available ledger; validates the chosen one.
        ledger = resolve_sales_ledger(db, user, payload.get("sales_ledger"))
        if ledger:
            payload["sales_ledger"] = ledger
    if body.vat_rate is not None and lines:
        subtotal = sum(float(l.get("amount") or 0) for l in lines)
        payload["vat_amount"] = round(subtotal * float(body.vat_rate) / 100.0, 2)
    total = _compute_total(
        body.amount, lines, payload.get("vat_amount"), body.vat_rate
    )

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
    audit.log(db, user.id, "create", voucher.id, before=None, after=payload, device=_device(request))
    db.commit()
    db.refresh(voucher)
    manager.broadcast("voucher.created", {"voucher_id": voucher.id}, only_user=user.username, roles=("admin", "manager"))
    return voucher


@router.patch("/{voucher_id}", response_model=schemas.VoucherOut)
def update_voucher(
    request: Request,
    voucher_id: int,
    body: schemas.VoucherUpdate,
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
    lines = _normalize_lines(merged.get("lines") or [])
    merged["lines"] = lines
    voucher_type = merged.get("voucher_type", voucher.voucher_type)
    if voucher_type in ("sales_invoice", "sales_order"):
        if "sales_ledger" in changes:
            ledger = resolve_sales_ledger(db, user, changes.get("sales_ledger"))
        elif not merged.get("sales_ledger"):
            ledger = resolve_sales_ledger(db, user, None)
        else:
            ledger = None
        if ledger:
            merged["sales_ledger"] = ledger
    _check_stock(db, lines)
    if merged.get("vat_rate") is not None and lines:
        subtotal = sum(float(l.get("amount") or 0) for l in lines)
        merged["vat_amount"] = round(subtotal * float(merged["vat_rate"]) / 100.0, 2)
    total = _compute_total(merged.get("amount"), lines, merged.get("vat_amount"), merged.get("vat_rate"))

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
    audit.log(db, user.id, "update", voucher.id, before=before, after=merged, device=_device(request))
    db.commit()
    db.refresh(voucher)
    manager.broadcast("voucher.updated", {"voucher_id": voucher.id}, only_user=user.username, roles=("admin", "manager"))
    return voucher


@router.post("/{voucher_id}/cancel", response_model=schemas.VoucherOut)
def cancel_voucher(
    request: Request,
    voucher_id: int,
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
    audit.log(db, user.id, "cancel", voucher.id, before=before, after={"status": voucher.status}, device=_device(request))
    db.commit()
    db.refresh(voucher)
    manager.broadcast("voucher.cancelled", {"voucher_id": voucher.id}, only_user=user.username, roles=("admin", "manager"))
    return voucher


@router.delete("/{voucher_id}")
def delete_voucher(
    request: Request,
    voucher_id: int,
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
        audit.log(db, user.id, "delete", voucher.id, before=before, after={"status": "deleted"}, device=_device(request))
        db.commit()
        manager.broadcast("voucher.deleted", {"voucher_ids": [voucher_id_int]}, only_user=user.username, roles=("admin", "manager"))
        return {"deleted": True, "id": voucher_id_int, "tally": "cancel queued"}

    audit.log(db, user.id, "delete", voucher.id, before=before, after=None, device=_device(request))
    db.query(OutboxItem).filter(OutboxItem.voucher_id == voucher.id).delete()
    db.delete(voucher)
    db.commit()
    manager.broadcast("voucher.deleted", {"voucher_ids": [voucher_id_int]}, only_user=user.username, roles=("admin", "manager"))
    return {"deleted": True, "id": voucher_id_int}
