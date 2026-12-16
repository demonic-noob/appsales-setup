import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VoucherKind = Literal["sales_order", "sales_invoice", "receipt"]


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: str
    tally_salesman_name: str | None = None
    is_active: bool = True


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=72)
    full_name: str = ""
    role: Literal["admin", "manager", "salesman"] = "salesman"
    tally_salesman_name: str | None = None


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: Literal["admin", "manager", "salesman"] | None = None
    tally_salesman_name: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=72)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=72)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None = None
    voucher_id: int | None = None
    voucher_number: str | None = None
    party_name: str | None = None
    action: str
    before: dict | None = None
    after: dict | None = None
    device: str | None = None
    created_at: dt.datetime


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tally_guid: str | None = None
    name: str
    parent_group: str | None = None
    gstin: str | None = None
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    contact_person: str | None = None
    salesman: str | None = None
    balance: float


class CustomerAssign(BaseModel):
    salesman: str | None = None
    name: str | None = None
    gstin: str | None = None
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    contact_person: str | None = None


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tally_guid: str | None = None
    name: str
    unit: str | None = None
    hsn: str | None = None
    rate: float
    stock: float


class VoucherLine(BaseModel):
    item_name: str = Field(min_length=1, max_length=255)
    quantity: float = Field(default=1.0, ge=0, le=1_000_000_000)
    rate: float = Field(default=0.0, ge=0, le=1_000_000_000)
    amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    unit: str | None = None
    hsn: str | None = None


class VoucherCreate(BaseModel):
    voucher_type: VoucherKind
    date: dt.date
    party_name: str = Field(min_length=1, max_length=255)
    party_gstin: str | None = None
    party_address: str | None = None
    voucher_number: str | None = None
    reference_no: str | None = None
    narration: str | None = None
    bank_ledger: str | None = None
    transaction_type: str | None = None
    cheque_no: str | None = None
    cheque_bank: str | None = None
    cheque_date: dt.date | None = None
    place_of_supply: str | None = None
    vat_rate: float | None = Field(default=None, ge=0, le=100)
    vat_amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    lpo_no: str | None = None
    lpo_date: dt.date | None = None
    do_no: str | None = None
    do_date: dt.date | None = None
    contact_person: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    notes: str | None = None
    amount_in_words: str | None = None
    lines: list[VoucherLine] = Field(default_factory=list, max_length=500)


class VoucherUpdate(BaseModel):
    voucher_type: VoucherKind | None = None
    date: dt.date | None = None
    party_name: str | None = None
    party_gstin: str | None = None
    party_address: str | None = None
    voucher_number: str | None = None
    reference_no: str | None = None
    narration: str | None = None
    bank_ledger: str | None = None
    transaction_type: str | None = None
    cheque_no: str | None = None
    cheque_bank: str | None = None
    cheque_date: dt.date | None = None
    place_of_supply: str | None = None
    vat_rate: float | None = Field(default=None, ge=0, le=100)
    vat_amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    lpo_no: str | None = None
    lpo_date: dt.date | None = None
    do_no: str | None = None
    do_date: dt.date | None = None
    contact_person: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    notes: str | None = None
    amount_in_words: str | None = None
    lines: list[VoucherLine] | None = Field(default=None, max_length=500)


class VoucherOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tally_guid: str | None = None
    voucher_type: str
    voucher_number: str | None = None
    date: dt.date
    party_name: str = Field(min_length=1, max_length=255)
    amount: float
    status: str
    source: str
    sync_error: str | None = None
    payload: dict
    created_by: int | None = None
    updated_at: dt.datetime


class BankOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class CompanyProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str = ""
    address: str = ""
    trn: str = ""
    email: str = ""
    website: str = ""
    phones: str = ""
    bank_beneficiary: str = ""
    bank_account_no: str = ""
    bank_name: str = ""
    bank_swift: str = ""
    bank_iban: str = ""
    cheque_favour: str = ""
    declaration: str = ""
    signatory: str = ""


class CompanyProfileUpdate(BaseModel):
    name: str | None = None
    address: str | None = None
    trn: str | None = None
    email: str | None = None
    website: str | None = None
    phones: str | None = None
    bank_beneficiary: str | None = None
    bank_account_no: str | None = None
    bank_name: str | None = None
    bank_swift: str | None = None
    bank_iban: str | None = None
    cheque_favour: str | None = None
    declaration: str | None = None
    signatory: str | None = None


class SyncStatus(BaseModel):
    tally_enabled: bool
    tally_online: bool | None = None
    last_error: str | None = None
    last_full_sync: str | None = None
    last_master_sync: str | None = None
    last_item_sync: str | None = None
    counts: dict[str, int]
    pending_outbox: int
