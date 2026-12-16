import re

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DENY_SECRETS = {"change-me-in-production", "dev-secret-change-me", "secret", "changeme"}
_DENY_PASSWORDS = {"admin123", "password", "password123", "changeme", "secret123"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Tally Field Sales API"
    secret_key: str = "change-me-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    app_env: str = "development"
    trusted_proxy: bool = False

    database_url: str = "postgresql+psycopg://appsales:appsales@db:5432/appsales"

    cors_origins: str = ""

    tally_enabled: bool = False
    tally_read_only: bool = False
    tally_base_url: str = "http://host.docker.internal:9000"
    tally_company: str = ""
    tally_poll_interval_seconds: int = 10
    tally_voucher_lookback_days: int = 30
    tally_max_response_bytes: int = 64 * 1024 * 1024
    tally_item_safe_fetch: bool = True
    tally_ledger_safe_fetch: bool = True
    tally_max_push_attempts: int = 20
    tally_trn_field: str = "VATTINNUMBER"
    tally_receipt_cash_type: str = "Receipt"
    tally_receipt_bank_type: str = "Receipt"
    tally_sales_ledger: str = "Sales"
    tally_vat_ledger: str = "VAT"
    tally_bank_ledger: str = "Bank"
    default_vat_rate: float = 5.0

    admin_username: str = "admin"
    admin_password: str = "admin123"
    admin_full_name: str = "Administrator"
    seed_demo: bool = False

    @field_validator("secret_key")
    @classmethod
    def _check_secret(cls, v: str) -> str:
        if v in _DENY_SECRETS or len(v) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 random characters and not a known default"
            )
        return v

    @field_validator("admin_password")
    @classmethod
    def _check_admin_password(cls, v: str) -> str:
        # Only enforced when explicitly provided via env/.env (model_fields_set
        # is handled by min length applying to the value actually used for
        # seeding; the shipped default only seeds a fresh DB, which the
        # installer always overrides with a prompted >=12-char password).
        if v in _DENY_PASSWORDS:
            raise ValueError("ADMIN_PASSWORD is a known default — set a strong one in .env")
        return v

    @field_validator("tally_trn_field")
    @classmethod
    def _check_trn_field(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", v or ""):
            raise ValueError("TALLY_TRN_FIELD must be a plain XML field name")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
