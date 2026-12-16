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
    # Secure by default: docs/CORS-* are only enabled when a deploy
    # explicitly sets APP_ENV=development (run_local.sh does).
    app_env: str = "production"
    trusted_proxy: bool = False
    # Comma-separated Host allowlist for TrustedHostMiddleware; empty = off.
    allowed_hosts: str = ""

    database_url: str = ""

    cors_origins: str = ""

    tally_enabled: bool = False
    tally_read_only: bool = False
    tally_base_url: str = "http://host.docker.internal:9000"
    tally_company: str = ""
    # Kept small: every full sync exports this window (in 7-day chunks).
    # A 30-day window is the classic trigger for Tally MAV crashes on
    # large companies; already-synced older vouchers are unaffected.
    tally_voucher_lookback_days: int = 7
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
        if v in _DENY_PASSWORDS or len(v) < 12:
            raise ValueError(
                "ADMIN_PASSWORD must be at least 12 characters and not a known default"
            )
        return v

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("DATABASE_URL must be set in .env (no built-in default)")
        return v

    @field_validator("tally_trn_field")
    @classmethod
    def _check_trn_field(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", v or ""):
            raise ValueError("TALLY_TRN_FIELD must be a plain XML field name")
        return v

    @property
    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
