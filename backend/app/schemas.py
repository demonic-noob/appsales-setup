import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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
    sales_ledgers: list[str] = []
    is_active: bool = True

    @field_validator("sales_ledgers", mode="before")
    @classmethod
    def _none_to_empty(cls, value):
        return value or []


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=72)
    full_name: str = Field(default="", max_length=255)
    role: Literal["admin", "manager", "salesman"] = "salesman"
    tally_salesman_name: str | None = Field(default=None, max_length=255)
    sales_ledgers: list[str] | None = Field(default=None, max_length=50)


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=255)
    role: Literal["admin", "manager", "salesman"] | None = None
    tally_salesman_name: str | None = Field(default=None, max_length=255)
    sales_ledgers: list[str] | None = Field(default=None, max_length=50)
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=72)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=72)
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
    salesman: str | None = Field(default=None, max_length=255)
    name: str | None = Field(default=None, max_length=255)
    gstin: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=2000)
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=320)
    contact_person: str | None = Field(default=None, max_length=255)


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tally_guid: str | None = None
    name: str
    unit: str | None = Field(default=None, max_length=32)
    hsn: str | None = Field(default=None, max_length=32)
    rate: float
    stock: float


class VoucherLine(BaseModel):
    item_name: str = Field(min_length=1, max_length=255)
    quantity: float = Field(default=1.0, ge=0, le=1_000_000_000)
    rate: float = Field(default=0.0, ge=0, le=1_000_000_000)
    amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    unit: str | None = Field(default=None, max_length=32)
    hsn: str | None = Field(default=None, max_length=32)


class VoucherCreate(BaseModel):
    voucher_type: VoucherKind
    date: dt.date
    party_name: str = Field(min_length=1, max_length=255)
    party_gstin: str | None = Field(default=None, max_length=64)
    party_address: str | None = Field(default=None, max_length=2000)
    voucher_number: str | None = Field(default=None, max_length=64)
    reference_no: str | None = Field(default=None, max_length=128)
    narration: str | None = Field(default=None, max_length=2000)
    bank_ledger: str | None = Field(default=None, max_length=255)
    transaction_type: str | None = Field(default=None, max_length=64)
    cheque_no: str | None = Field(default=None, max_length=64)
    cheque_bank: str | None = Field(default=None, max_length=255)
    cheque_date: dt.date | None = None
    place_of_supply: str | None = Field(default=None, max_length=255)
    sales_ledger: str | None = Field(default=None, max_length=255)
    vat_rate: float | None = Field(default=None, ge=0, le=100)
    vat_amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    lpo_no: str | None = Field(default=None, max_length=128)
    lpo_date: dt.date | None = None
    do_no: str | None = Field(default=None, max_length=128)
    do_date: dt.date | None = None
    contact_person: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=64)
    contact_email: str | None = Field(default=None, max_length=320)
    notes: str | None = Field(default=None, max_length=2000)
    amount_in_words: str | None = Field(default=None, max_length=500)
    lines: list[VoucherLine] = Field(default_factory=list, max_length=500)


class VoucherUpdate(BaseModel):
    voucher_type: VoucherKind | None = None
    date: dt.date | None = None
    party_name: str | None = Field(default=None, min_length=1, max_length=255)
    party_gstin: str | None = Field(default=None, max_length=64)
    party_address: str | None = Field(default=None, max_length=2000)
    voucher_number: str | None = Field(default=None, max_length=64)
    reference_no: str | None = Field(default=None, max_length=128)
    narration: str | None = Field(default=None, max_length=2000)
    bank_ledger: str | None = Field(default=None, max_length=255)
    transaction_type: str | None = Field(default=None, max_length=64)
    cheque_no: str | None = Field(default=None, max_length=64)
    cheque_bank: str | None = Field(default=None, max_length=255)
    cheque_date: dt.date | None = None
    place_of_supply: str | None = Field(default=None, max_length=255)
    sales_ledger: str | None = Field(default=None, max_length=255)
    vat_rate: float | None = Field(default=None, ge=0, le=100)
    vat_amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    amount: float | None = Field(default=None, ge=0, le=1_000_000_000_000)
    lpo_no: str | None = Field(default=None, max_length=128)
    lpo_date: dt.date | None = None
    do_no: str | None = Field(default=None, max_length=128)
    do_date: dt.date | None = None
    contact_person: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=64)
    contact_email: str | None = Field(default=None, max_length=320)
    notes: str | None = Field(default=None, max_length=2000)
    amount_in_words: str | None = Field(default=None, max_length=500)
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
    name: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=2000)
    trn: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=320)
    website: str | None = Field(default=None, max_length=255)
    phones: str | None = Field(default=None, max_length=255)
    bank_beneficiary: str | None = Field(default=None, max_length=255)
    bank_account_no: str | None = Field(default=None, max_length=64)
    bank_name: str | None = Field(default=None, max_length=255)
    bank_swift: str | None = Field(default=None, max_length=32)
    bank_iban: str | None = Field(default=None, max_length=64)
    cheque_favour: str | None = Field(default=None, max_length=255)
    declaration: str | None = Field(default=None, max_length=2000)
    signatory: str | None = Field(default=None, max_length=255)


class SyncStatus(BaseModel):
    tally_enabled: bool
    tally_online: bool | None = None
    last_error: str | None = None
    last_full_sync: str | None = None
    last_master_sync: str | None = None
    last_item_sync: str | None = None
    counts: dict[str, int]
    pending_outbox: int
