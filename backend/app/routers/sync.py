import time
from collections import deque

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import schemas
from ..config import settings
from ..db import SessionLocal, get_db
from ..deps import get_current_user, require_roles
from ..models import OutboxItem, SyncState, User, Voucher
from ..services import sync as sync_service

router = APIRouter(prefix="/sync", tags=["sync"])


def _run_bg() -> None:
    db = SessionLocal()
    try:
        sync_service.run_full_sync(db)
    finally:
        db.close()


def _run_master_bg() -> None:
    db = SessionLocal()
    try:
        sync_service.run_master_sync(db)
    finally:
        db.close()


@router.get("/status", response_model=schemas.SyncStatus)
def status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    counts = dict(
        db.query(Voucher.status, func.count(Voucher.id))
        .group_by(Voucher.status)
        .all()
    )
    pending = (
        db.query(func.count(OutboxItem.id))
        .filter(OutboxItem.status == "pending")
        .scalar()
        or 0
    )
    state = db.get(SyncState, "last_full_sync")
    masters_state = db.get(SyncState, "last_master_sync")
    items_state = db.get(SyncState, "last_item_sync")
    online_state = db.get(SyncState, "tally_online")
    error_state = db.get(SyncState, "tally_last_error")
    online = None
    if online_state is not None:
        online = online_state.value == "1"
    return schemas.SyncStatus(
        tally_enabled=settings.tally_enabled,
        tally_online=online,
        last_error=(
            None
            if user.role == "salesman"
            else ((error_state.value or None) if error_state else None)
        ),
        last_full_sync=state.value if state else None,
        last_master_sync=masters_state.value if masters_state else None,
        last_item_sync=items_state.value if items_state else None,
        counts=counts,
        pending_outbox=pending,
    )


@router.post("/items")
def sync_items(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager", "salesman")),
):
    _rate_check("items:" + user.username, limit=10)
    return sync_service.run_item_sync(db)


@router.post("/masters")
def sync_masters(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    _rate_check("masters:" + user.username, limit=5)
    return sync_service.run_master_sync(db)


_push_hits: dict[str, deque] = {}


def _rate_check(username: str, limit: int = 10) -> None:
    now = time.monotonic()
    bucket = _push_hits.setdefault(username, deque())
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= limit:
        raise HTTPException(status_code=429, detail="Too many push requests. Slow down.")
    bucket.append(now)


@router.post("/run")
def run_sync(
    background_tasks: BackgroundTasks,
    user: User = Depends(require_roles("admin", "manager")),
):
    _rate_check("run:" + user.username, limit=5)
    background_tasks.add_task(_run_bg)
    return {"status": "started"}


@router.post("/push")
def push(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager", "salesman")),
):
    _rate_check(user.username)
    return sync_service.run_push_only(db)
