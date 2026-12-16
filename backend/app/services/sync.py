import datetime as dt
import threading
from functools import wraps

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Bank, Customer, Item, OutboxItem, SalesLedger, SyncState, User, Voucher, utcnow
from .events import manager
from .tally import TallyClient, TallyError
from .tally_xml import INTERNAL_VCHTYPE

# Single-flight: only one sync operation (full/master/item/push) may run
# at a time, whatever triggered it (scheduler, BackgroundTasks after a
# voucher write, or a manual API call). Interleaved syncs overlapping on
# Tally are what provoke its memory-access crashes. RLock so run_full_sync
# may call the also-wrapped push_outbox on the same thread.
_SYNC_LOCK = threading.RLock()


def _single_flight(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not _SYNC_LOCK.acquire(blocking=False):
            return {"tally": "busy", "skipped": True, "pushed": 0, "failed": 0}
        try:
            return fn(*args, **kwargs)
        finally:
            _SYNC_LOCK.release()

    return wrapper


def _to_float(value) -> float:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _parse_qty(value) -> float:
    """Parse Tally quantities like '310.00/NOS' or '-3 NOS'."""
    if value is None:
        return 0.0
    text = str(value).replace(",", "").strip()
    token = text.split("/")[0].split()[0] if text else ""
    try:
        return float(token)
    except ValueError:
        return 0.0


def _parse_date(value) -> dt.date | None:
    text = str(value).strip()
    for fmt in ("%Y%m%d", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _clean_address_lines(lines: list[str]) -> str | None:
    cleaned: list[str] = []
    for line in lines:
        text = line.strip()
        # Tally exports address lists with a literal "String" marker line.
        if not text or text.lower() == "string":
            continue
        if cleaned and cleaned[-1] == text:
            continue
        cleaned.append(text)
    return "\n".join(cleaned) if cleaned else None


def _extract_address(data: dict) -> str | None:
    addr = data.get("ADDRESS")
    if isinstance(addr, str) and addr.strip():
        return _clean_address_lines(addr.splitlines())
    alist = data.get("ADDRESS.LIST")
    if isinstance(alist, list):
        lines: list[str] = []
        for item in alist:
            if isinstance(item, str):
                lines.append(item)
            elif isinstance(item, dict):
                for value in item.values():
                    if isinstance(value, str):
                        lines.append(value)
        return _clean_address_lines(lines)
    return None


def _set_state(db: Session, key: str, value: str) -> None:
    from sqlalchemy.exc import IntegrityError

    state = db.get(SyncState, key)
    if state is None:
        try:
            with db.begin_nested():
                db.add(SyncState(key=key, value=value))
                db.flush()
            return
        except IntegrityError:
            state = db.get(SyncState, key)
    if state is not None:
        state.value = value
        state.updated_at = utcnow()


def _get_state(db: Session, key: str) -> str | None:
    state = db.get(SyncState, key)
    return state.value if state else None


def _error_text(exc: Exception) -> str:
    import logging

    logging.getLogger(__name__).warning("sync error", exc_info=exc)
    return "Tally sync failed; see server logs"


def upsert_customer(db: Session, data: dict) -> None:
    name = str(data.get("NAME") or data.get("LEDGERNAME") or "").strip()
    if not name:
        return
    parent = data.get("PARENT") or data.get("PARENTGROUP")
    if parent and "debtor" not in str(parent).lower():
        return
    guid = data.get("GUID")
    customer = None
    if guid:
        customer = db.query(Customer).filter(Customer.tally_guid == guid).first()
    if customer is None:
        customer = db.query(Customer).filter(Customer.name == name).first()
    if customer is None:
        customer = Customer(name=name)
        db.add(customer)
    else:
        customer.name = name
    customer.tally_guid = data.get("GUID") or customer.tally_guid
    customer.parent_group = parent or customer.parent_group
    customer.gstin = (
        data.get(settings.tally_trn_field)
        or data.get("VATTINNUMBER")
        or data.get("PARTYGSTIN")
        or customer.gstin
    )
    address = _extract_address(data)
    if address:
        customer.address = address
    phone = (
        data.get("LEDGERPHONE") or data.get("LEDGERMOBILE") or data.get("PHONE")
    )
    if phone:
        customer.phone = phone
    customer.email = data.get("EMAIL") or customer.email
    contact = (
        data.get("CONTACTNAME")
        or data.get("CONTACTPERSON")
        or data.get("LEDGERCONTACT")
    )
    if contact:
        customer.contact_person = contact
    if data.get("CLOSINGBALANCE") is not None:
        customer.balance = _to_float(data.get("CLOSINGBALANCE"))
    customer.raw = {
        key: data[key]
        for key in ("GUID", "NAME", "PARENT", "PARTYGSTIN", "ADDRESS", "ADDRESS.LIST")
        if data.get(key) is not None
    }
    customer.updated_at = utcnow()


def upsert_bank(db: Session, data: dict) -> None:
    name = str(data.get("NAME") or data.get("LEDGERNAME") or "").strip()
    if not name:
        return
    parent = str(data.get("PARENT") or data.get("PARENTGROUP") or "").lower()
    if "bank" not in parent:
        return
    guid = data.get("GUID")
    bank = None
    if guid:
        bank = db.query(Bank).filter(Bank.tally_guid == guid).first()
    if bank is None:
        bank = db.query(Bank).filter(Bank.name == name).first()
    if bank is None:
        bank = Bank(name=name)
        db.add(bank)
    else:
        bank.name = name
    bank.tally_guid = data.get("GUID") or bank.tally_guid
    bank.updated_at = utcnow()


def upsert_item(db: Session, data: dict) -> None:
    name = str(data.get("NAME") or data.get("STOCKITEMNAME") or "").strip()
    if not name:
        return
    guid = data.get("GUID")
    item = None
    if guid:
        item = db.query(Item).filter(Item.tally_guid == guid).first()
    if item is None:
        item = db.query(Item).filter(Item.name == name).first()
    if item is None:
        item = Item(name=name)
        db.add(item)
    else:
        item.name = name
    item.tally_guid = data.get("GUID") or item.tally_guid
    item.unit = data.get("BASEUNITS") or item.unit
    item.hsn = data.get("GSTHSNNAME") or item.hsn
    if data.get("CLOSINGRATE") is not None:
        item.rate = _parse_qty(data.get("CLOSINGRATE"))
    if data.get("CLOSINGBALANCE") is not None:
        item.stock = _parse_qty(data.get("CLOSINGBALANCE"))
    item.raw = {
        key: data[key]
        for key in ("GUID", "NAME", "BASEUNITS", "CLOSINGRATE", "CLOSINGBALANCE", "GSTHSNNAME")
        if data.get(key) is not None
    }
    item.updated_at = utcnow()


def _extract_order_no(data: dict) -> str | None:
    """First ORDERNO from inventory batch allocations, if present."""
    entries = data.get("ALLINVENTORYENTRIES.LIST")
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        batches = entry.get("BATCHALLOCATIONS.LIST")
        if isinstance(batches, list):
            for batch in batches:
                if isinstance(batch, dict) and batch.get("ORDERNO"):
                    return str(batch["ORDERNO"])
        if entry.get("ORDERNO"):
            return str(entry["ORDERNO"])
    return None


def upsert_voucher(db: Session, data: dict) -> Voucher | None:
    tally_type = str(data.get("VOUCHERTYPENAME", "")).strip().lower()
    vtype = INTERNAL_VCHTYPE.get(tally_type)
    if vtype is None:
        return None
    guid = data.get("GUID")
    number = data.get("VOUCHERNUMBER")
    vdate = _parse_date(data.get("DATE"))
    if vdate is None:
        return None

    voucher = None
    if guid:
        voucher = db.query(Voucher).filter(Voucher.tally_guid == guid).first()
    master_id = data.get("MASTERID")
    if voucher is None and master_id:
        voucher = db.query(Voucher).filter(
            Voucher.tally_master_id == str(master_id)
        ).first()
    if voucher is None and number:
        voucher = (
            db.query(Voucher)
            .filter(
                Voucher.voucher_number == number,
                Voucher.voucher_type == vtype,
                Voucher.date == vdate,
            )
            .first()
        )
    if voucher is None:
        # Last resort for orders we pushed before MASTERID was captured:
        # match an unlinked local voucher with same type/date/party/amount
        # so the Tally number replaces our APP-##### instead of duplicating.
        voucher = (
            db.query(Voucher)
            .filter(
                Voucher.voucher_type == vtype,
                Voucher.date == vdate,
                Voucher.party_name == str(data.get("PARTYLEDGERNAME", "") or "").strip(),
                Voucher.tally_master_id.is_(None),
                Voucher.amount == abs(_to_float(data.get("AMOUNT"))),
            )
            .order_by(Voucher.id)
            .first()
        )
    if voucher is None:
        voucher = Voucher(
            voucher_type=vtype,
            voucher_number=number,
            date=vdate,
            party_name=str(data.get("PARTYLEDGERNAME", "") or "").strip(),
            source="tally",
        )
        db.add(voucher)

    voucher.tally_guid = guid or voucher.tally_guid
    voucher.tally_master_id = data.get("MASTERID") or voucher.tally_master_id
    voucher.tally_alter_id = data.get("ALTERID") or voucher.tally_alter_id
    voucher.party_name = str(data.get("PARTYLEDGERNAME") or voucher.party_name or "").strip()
    voucher.amount = abs(_to_float(data.get("AMOUNT")))
    voucher.voucher_number = number or voucher.voucher_number
    order_no = _extract_order_no(data) or (
        str(data["REFERENCE"]).strip() if vtype == "sales_order" and data.get("REFERENCE") else None
    )
    if order_no:
        payload = dict(voucher.payload or {})
        payload["order_no"] = order_no
        voucher.payload = payload
    voucher.source = "tally"
    voucher.status = "synced"
    voucher.sync_error = None
    voucher.updated_at = utcnow()
    return voucher


def _prune_missing(db: Session, model, seen_guids: set[str]) -> None:
    """Delete GUID-linked rows Tally no longer returns (renamed away /
    deleted masters). Rows without a GUID (local/demo) are kept."""
    if not seen_guids:
        return
    # Dedupe any duplicate GUID rows (overlapping pulls can double-insert).
    dup_guids = [
        guid
        for (guid,) in db.query(model.tally_guid)
        .filter(model.tally_guid.isnot(None))
        .group_by(model.tally_guid)
        .having(func.count(model.id) > 1)
        .all()
    ]
    for guid in dup_guids:
        rows = (
            db.query(model)
            .filter(model.tally_guid == guid)
            .order_by(model.id)
            .all()
        )
        for extra in rows[1:]:
            db.delete(extra)
    db.flush()
    db.query(model).filter(
        model.tally_guid.isnot(None),
        ~model.tally_guid.in_(seen_guids),
    ).delete(synchronize_session="fetch")


def _prune_local_missing(db: Session, model, seen_names: set[str]) -> None:
    if not seen_names:
        return
    db.query(model).filter(
        model.tally_guid.is_(None),
        ~model.name.in_(seen_names),
    ).delete(synchronize_session="fetch")


def _upsert_sales_ledger(db: Session, data: dict) -> None:
    name = str(data.get("NAME") or data.get("LEDGERNAME") or "").strip()
    if not name:
        return
    ledger = db.query(SalesLedger).filter(SalesLedger.name == name).first()
    if ledger is None:
        ledger = SalesLedger(name=name)
        db.add(ledger)
    ledger.tally_guid = data.get("GUID") or ledger.tally_guid
    ledger.updated_at = utcnow()


def pull_ledgers(db: Session, client: TallyClient) -> dict:
    result = {"ledgers": 0, "banks": 0}
    ledgers = client.get_ledgers()
    banks = 0
    ledger_guids: set[str] = set()
    debtor_names: set[str] = set()
    for entry in ledgers:
        if entry.get("GUID"):
            ledger_guids.add(str(entry["GUID"]))
        parent = str(entry.get("PARENT") or entry.get("PARENTGROUP") or "").lower()
        if "debtor" in parent:
            debtor_names.add(
                str(entry.get("NAME") or entry.get("LEDGERNAME") or "").strip()
            )
        upsert_customer(db, entry)
        if "bank" in parent:
            upsert_bank(db, entry)
            banks += 1
        if "sales account" in parent:
            _upsert_sales_ledger(db, entry)
    db.flush()
    _prune_missing(db, Customer, ledger_guids)
    if debtor_names:
        # Also drop local-only rows whose name Tally no longer has
        # (e.g. a ledger renamed away after being auto-created).
        db.query(Customer).filter(~Customer.name.in_(debtor_names)).delete(
            synchronize_session="fetch"
        )
    _prune_missing(db, Bank, ledger_guids)
    result["ledgers"] = len(ledgers)
    result["banks"] = banks
    db.commit()
    return result


def pull_items(db: Session, client: TallyClient) -> dict:
    items = client.get_items()
    item_guids: set[str] = set()
    item_names: set[str] = set()
    for entry in items:
        if entry.get("GUID"):
            item_guids.add(str(entry["GUID"]))
        if entry.get("NAME") or entry.get("STOCKITEMNAME"):
            item_names.add(str(entry.get("NAME") or entry.get("STOCKITEMNAME")))
        upsert_item(db, entry)
    db.flush()
    _prune_missing(db, Item, item_guids)
    _prune_local_missing(db, Item, item_names)
    db.commit()
    return {"items": len(items)}


def pull_masters(db: Session, client: TallyClient) -> dict:
    result = pull_ledgers(db, client)
    result.update(pull_items(db, client))
    return result


def pull_vouchers(db: Session, client: TallyClient, lookback_days: int | None = None) -> int:
    days = lookback_days or settings.tally_voucher_lookback_days
    to_date = dt.date.today()
    from_date = to_date - dt.timedelta(days=days)
    # Use light=True (omit ALLINVENTORYENTRIES.LIST) to prevent TallyPrime
    # Memory Access Violation crashes on large voucher exports.
    vouchers = client.get_vouchers(from_date, to_date, light=True)

    seen_ids: set[int] = set()
    for entry in vouchers:
        voucher = upsert_voucher(db, entry)
        if voucher is not None:
            seen_ids.add(voucher.id)

    deleted_ids: list[int] = []
    stale = (
        db.query(Voucher)
        .filter(
            Voucher.tally_guid.isnot(None),
            Voucher.status.in_(("synced", "deleted")),
            Voucher.date >= from_date,
            Voucher.date <= to_date,
        )
        .all()
    )
    for voucher in stale:
        if voucher.id in seen_ids:
            continue
        voucher.status = "deleted"
        voucher.updated_at = utcnow()
        deleted_ids.append(voucher.id)
    db.commit()
    if deleted_ids:
        manager.broadcast(
            "voucher.deleted", {"voucher_ids": deleted_ids}, roles=("admin", "manager")
        )
    return len(vouchers)


def _build_narration(payload: dict) -> str | None:
    parts: list[str] = []
    narration = payload.get("narration")
    if narration:
        parts.append(str(narration))
    if payload.get("lpo_no"):
        text = f"LPO No: {payload['lpo_no']}"
        if payload.get("lpo_date"):
            text += f" ({payload['lpo_date']})"
        parts.append(text)
    if payload.get("do_no"):
        text = f"DO No: {payload['do_no']}"
        if payload.get("do_date"):
            text += f" ({payload['do_date']})"
        parts.append(text)
    if payload.get("contact_person"):
        parts.append(f"Contact: {payload['contact_person']}")
    if payload.get("contact_phone"):
        parts.append(f"Tel: {payload['contact_phone']}")
    if payload.get("contact_email"):
        parts.append(f"Email: {payload['contact_email']}")
    if payload.get("notes"):
        parts.append(f"Notes: {payload['notes']}")
    return " | ".join(parts) if parts else None


def _voucher_dict(voucher: Voucher, action: str = "Create") -> dict:
    payload = voucher.payload or {}
    txn = str(payload.get("transaction_type") or "").strip().lower()
    if voucher.voucher_type == "receipt" and txn not in ("", "cash"):
        default_bank = settings.tally_bank_ledger
    else:
        default_bank = "Cash"
    tally_voucher_type = None
    if voucher.voucher_type == "receipt":
        tally_voucher_type = (
            settings.tally_receipt_cash_type
            if txn in ("", "cash")
            else settings.tally_receipt_bank_type
        )
    return {
        "voucher_type": voucher.voucher_type,
        "tally_voucher_type": tally_voucher_type,
        "date": voucher.date,
        "voucher_number": voucher.voucher_number,
        "party_name": voucher.party_name,
        "party_gstin": payload.get("party_gstin"),
        "party_address": payload.get("party_address"),
        "reference_no": payload.get("reference_no") or payload.get("lpo_no"),
        "narration": _build_narration(payload),
        "lines": payload.get("lines", []),
        "amount": float(voucher.amount or 0),
        "bank_ledger": payload.get("bank_ledger") or default_bank,
        "transaction_type": payload.get("transaction_type"),
        "cheque_no": payload.get("cheque_no"),
        "cheque_bank": payload.get("cheque_bank"),
        "cheque_date": payload.get("cheque_date"),
        "place_of_supply": payload.get("place_of_supply"),
        "vat_rate": payload.get("vat_rate"),
        "vat_amount": payload.get("vat_amount"),
        "vat_ledger": settings.tally_vat_ledger,
        "sales_ledger": payload.get("sales_ledger") or settings.tally_sales_ledger,
        "lpo_no": payload.get("lpo_no"),
        "lpo_date": payload.get("lpo_date"),
        "do_no": payload.get("do_no"),
        "do_date": payload.get("do_date"),
        "contact_person": payload.get("contact_person"),
        "contact_phone": payload.get("contact_phone"),
        "contact_email": payload.get("contact_email"),
        "notes": payload.get("notes"),
        "amount_in_words": payload.get("amount_in_words"),
        "tally_master_id": voucher.tally_master_id,
        "tally_guid": voucher.tally_guid,
        "tally_alter_id": voucher.tally_alter_id,
        "action": action,
    }


def _reconcile_after_push(db: Session, client: TallyClient, voucher: Voucher) -> None:
    """Pull the just-pushed voucher back from Tally to capture its
    MASTERID/GUID/number, so later edits alter instead of duplicating."""
    if voucher.tally_master_id:
        return
    try:
        # Light export (headers only, no inventory entries): this runs
        # after EVERY push, so keep it cheap — full inventory data is
        # what blows up Tally's memory. Order numbers from inventory
        # allocations are filled in by the next full voucher pull.
        candidates = client.get_vouchers(
            voucher.date - dt.timedelta(days=2),
            voucher.date + dt.timedelta(days=2),
            light=True,
        )
    except Exception:
        return
    linked_guids = {
        guid
        for (guid,) in db.query(Voucher.tally_guid)
        .filter(Voucher.tally_guid.isnot(None), Voucher.id != voucher.id)
        .all()
    }
    for entry in candidates:
        tally_type = str(entry.get("VOUCHERTYPENAME", "")).strip().lower()
        if INTERNAL_VCHTYPE.get(tally_type) != voucher.voucher_type:
            continue
        if entry.get("PARTYLEDGERNAME", "") != voucher.party_name:
            continue
        if abs(_to_float(entry.get("AMOUNT"))) != abs(float(voucher.amount or 0)):
            continue
        guid = entry.get("GUID")
        if guid and guid in linked_guids:
            continue
        voucher.tally_guid = guid or voucher.tally_guid
        voucher.tally_master_id = entry.get("MASTERID") or voucher.tally_master_id
        voucher.tally_alter_id = entry.get("ALTERID") or voucher.tally_alter_id
        if entry.get("VOUCHERNUMBER"):
            voucher.voucher_number = str(entry["VOUCHERNUMBER"])
        order_no = _extract_order_no(entry)
        if order_no:
            payload = dict(voucher.payload or {})
            payload["order_no"] = order_no
            voucher.payload = payload
        return


def _next_order_number(db: Session) -> int:
    """Next Sales Order number continuing Tally's sequence (from the
    highest synced order number we know about)."""
    import re as _re

    highest = 0
    for (number,) in (
        db.query(Voucher.voucher_number)
        .filter(
            Voucher.voucher_type == "sales_order",
            Voucher.status == "synced",
        )
        .all()
    ):
        match = _re.search(r"(\d+)\s*$", str(number or ""))
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


@_single_flight
def push_outbox(db: Session, limit: int = 50, client: TallyClient | None = None) -> dict:
    if not settings.tally_enabled:
        return {"pushed": 0, "failed": 0, "skipped": True}
    if settings.tally_read_only:
        return {"pushed": 0, "failed": 0, "skipped": True, "read_only": True}

    client = client or TallyClient()
    # Lazily fetched on first push that needs it (avoid a full ledger
    # export on every idle poll cycle — heavy on big Tally companies).
    _ledger_cache: dict = {"set": None}

    def _ensure_ledgers(voucher: Voucher) -> None:
        if _ledger_cache["set"] is None:
            try:
                _ledger_cache["set"] = {
                    str(entry.get("NAME") or entry.get("LEDGERNAME") or "")
                    .strip()
                    .lower()
                    for entry in client.get_ledgers()
                }
            except Exception:
                _ledger_cache["set"] = set()
        existing_ledgers = _ledger_cache["set"]
        payload = voucher.payload or {}
        needed: list[tuple[str, str]] = []
        if voucher.party_name:
            needed.append((voucher.party_name, "Sundry Debtors"))
        if voucher.voucher_type in ("sales_invoice", "sales_order"):
            needed.append(
                (
                    (voucher.payload or {}).get("sales_ledger")
                    or settings.tally_sales_ledger,
                    "Sales Accounts",
                )
            )
        if float(payload.get("vat_amount") or 0) > 0:
            needed.append((settings.tally_vat_ledger, "Duties & Taxes"))
        for name, parent in needed:
            key = name.strip().lower()
            if key in existing_ledgers:
                continue
            try:
                client.create_ledger(name, parent)
            except Exception:
                continue
            existing_ledgers.add(key)

    pending = (
        db.query(OutboxItem)
        .filter(OutboxItem.status == "pending")
        .order_by(OutboxItem.id)
        .limit(limit)
        .all()
    )
    pushed = 0
    failed = 0
    for entry in pending:
        voucher = db.get(Voucher, entry.voucher_id)
        if voucher is None:
            entry.status = "error"
            entry.error = "voucher missing"
            continue
        entry.status = "processing"
        entry.attempts += 1
        db.commit()
        try:
            if entry.operation == "cancel":
                client.delete_voucher(_voucher_dict(voucher))
                if voucher.status != "deleted":
                    voucher.status = "cancelled"
            else:
                _ensure_ledgers(voucher)
                action = "Alter" if voucher.tally_master_id else "Create"
                voucher_dict = _voucher_dict(voucher, action=action)
                if voucher.voucher_type == "sales_order" and action == "Create":
                    # Voucher No. == Order No., continuing Tally's sequence.
                    nxt = str(_next_order_number(db))
                    voucher_dict["voucher_number"] = nxt
                    voucher_dict["reference_no"] = nxt
                client.push_voucher(voucher_dict)
                _reconcile_after_push(db, client, voucher)
                if voucher.status != "deleted":
                    voucher.status = "synced"
            voucher.sync_error = None
            entry.status = "done"
            entry.processed_at = utcnow()
            pushed += 1
        except TallyError as exc:
            entry.error = str(exc)
            if voucher.status == "deleted":
                # User deleted it in the app: keep it hidden even if Tally
                # refuses the cancel, and stop retrying.
                voucher.sync_error = None
                entry.status = "failed"
            else:
                voucher.status = "failed"
                voucher.sync_error = str(exc)
                if entry.attempts < settings.tally_max_push_attempts:
                    entry.status = "pending"
                else:
                    entry.status = "failed"
            failed += 1
        voucher.updated_at = utcnow()
        db.commit()
        event = "voucher.synced" if entry.status == "done" else "voucher.failed"
        creator = db.get(User, voucher.created_by) if voucher.created_by else None
        manager.broadcast(
            event,
            {"voucher_id": voucher.id},
            only_user=creator.username if creator else None,
            roles=("admin", "manager"),
        )
    return {"pushed": pushed, "failed": failed, "skipped": False}


@_single_flight
def run_push_only(db: Session, client: TallyClient | None = None) -> dict:
    if not settings.tally_enabled:
        return {"tally": "disabled", "pushed": 0, "failed": 0}
    client = client or TallyClient()
    try:
        result = push_outbox(db, client=client)
        if result.get("failed"):
            _set_state(db, "tally_online", "0")
            _set_state(db, "tally_last_error", "Voucher push failed")
        else:
            _set_state(db, "tally_online", "1")
            _set_state(db, "tally_last_error", "")
            _set_state(db, "last_push_sync", utcnow().isoformat())
        db.commit()
        return {"tally": "ok", **result}
    except Exception as exc:
        _set_state(db, "tally_online", "0")
        _set_state(db, "tally_last_error", _error_text(exc))
        db.commit()
        return {"tally": "error", "error": _error_text(exc)}


@_single_flight
def run_master_sync(db: Session, client: TallyClient | None = None) -> dict:
    if not settings.tally_enabled:
        return {"tally": "disabled"}
    client = client or TallyClient()
    try:
        result = pull_ledgers(db, client)
        _set_state(db, "last_master_sync", utcnow().isoformat())
        _set_state(db, "tally_online", "1")
        _set_state(db, "tally_last_error", "")
        db.commit()
        return {"tally": "ok", **result}
    except Exception as exc:
        _set_state(db, "tally_online", "0")
        _set_state(db, "tally_last_error", _error_text(exc))
        db.commit()
        return {"tally": "error", "error": _error_text(exc)}


@_single_flight
def run_item_sync(db: Session, client: TallyClient | None = None) -> dict:
    if not settings.tally_enabled:
        return {"tally": "disabled"}
    client = client or TallyClient()
    try:
        result = pull_items(db, client)
        _set_state(db, "last_item_sync", utcnow().isoformat())
        _set_state(db, "tally_online", "1")
        _set_state(db, "tally_last_error", "")
        db.commit()
        return {"tally": "ok", **result}
    except Exception as exc:
        _set_state(db, "tally_online", "0")
        _set_state(db, "tally_last_error", _error_text(exc))
        db.commit()
        return {"tally": "error", "error": _error_text(exc)}


@_single_flight
def run_full_sync(db: Session, client: TallyClient | None = None) -> dict:
    if not settings.tally_enabled:
        return {"tally": "disabled"}
    client = client or TallyClient()
    result: dict = {"tally": "ok"}
    succeeded = 0

    try:
        result.update(pull_ledgers(db, client))
        succeeded += 1
    except Exception as exc:
        result["ledgers_error"] = _error_text(exc)

    try:
        result.update(pull_items(db, client))
        succeeded += 1
    except Exception as exc:
        result["items_error"] = _error_text(exc)

    try:
        result["vouchers"] = pull_vouchers(db, client)
        succeeded += 1
    except Exception as exc:
        result["vouchers_error"] = _error_text(exc)

    # Vouchers are only pushed to Tally from the explicit "Push to Tally"
    # action (/sync/push) — a pull must never write to Tally.

    # Online if any Tally phase succeeded — one slow phase timing out
    # shouldn't flip the tag to Offline while Tally is clearly up.
    reachable = succeeded > 0

    previous = _get_state(db, "tally_online")
    current = "1" if reachable else "0"
    _set_state(db, "tally_online", current)
    if reachable:
        _set_state(db, "tally_last_error", "")
    else:
        _set_state(
            db,
            "tally_last_error",
            str(
                result.get("ledgers_error")
                or result.get("items_error")
                or result.get("vouchers_error")
                or "Tally unreachable"
            ),
        )
    _set_state(db, "last_full_sync", utcnow().isoformat())
    db.commit()

    if previous != current:
        manager.broadcast(
            "tally.online" if reachable else "tally.offline",
            {"online": reachable},
        )
    manager.broadcast("sync.completed", result, roles=("admin", "manager"))
    return result
