from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Tally Field Sales API"
    secret_key: str = "change-me-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 12
    app_env: str = "development"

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

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
