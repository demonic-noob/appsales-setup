import asyncio
import datetime as dt
import time
from collections import deque
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings
from .db import Base, SessionLocal, engine
from .models import Bank, CompanyProfile, Customer, Item, User
from .routers import auth, banks as banks_router, company as company_router
from .routers import customers, items, sync as sync_router, vouchers, ws
from .routers import audit as audit_router
from .routers import users as users_router
from .security import hash_password
from .services import sync as sync_service
from .services.events import manager

scheduler = BackgroundScheduler()


def _poll_job() -> None:
    db = SessionLocal()
    try:
        sync_service.run_full_sync(db)
    finally:
        db.close()


def _seed() -> None:
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.username == settings.admin_username).first()
        if admin is None:
            db.add(
                User(
                    username=settings.admin_username,
                    hashed_password=hash_password(settings.admin_password),
                    full_name=settings.admin_full_name,
                    role="admin",
                )
            )
        if settings.seed_demo and db.query(Customer).count() == 0:
            db.add_all(
                [
                    Customer(name="Demo Traders", parent_group="Sundry Debtors", gstin="100123456700003", address="12 Market Road, Deira, Dubai", phone="9876543210", email="demo@traders.ae", contact_person="Ramesh", balance=12500.0),
                    Customer(name="Sharma Stores", parent_group="Sundry Debtors", gstin="100987654300003", address="Shop 4, Al Quoz, Dubai", phone="9812345678", email="sharma@stores.ae", contact_person="Anil Sharma", balance=4200.0),
                    Customer(name="Krishna Enterprises", parent_group="Sundry Debtors", gstin="", address="Warehouse 9, Sharjah", phone="9900112233", email="", contact_person="Krishna", balance=0.0),
                    Customer(name="ACTION DEVELOPMENT PACKING LLC", parent_group="Sundry Debtors", gstin="105117217700003", address="Office No:802, Alliance Insurance Building, Deira, Dubai, UAE", phone="505580501", email="", contact_person="MR.SEBASTIAN", balance=0.0),
                ]
            )
        if settings.seed_demo and db.query(Item).count() == 0:
            db.add_all(
                [
                    Item(name="Widget A", unit="Nos", rate=100.0, stock=500.0, hsn="8479"),
                    Item(name="Widget B", unit="Nos", rate=250.0, stock=200.0, hsn="8479"),
                    Item(name="Gadget Pro", unit="Nos", rate=1500.0, stock=40.0, hsn="8517"),
                ]
            )
        if settings.seed_demo and db.query(Bank).count() == 0:
            db.add_all(
                [
                    Bank(name="RAK Bank"),
                    Bank(name="Emirates NBD"),
                    Bank(name="Mashreq Bank"),
                    Bank(name="Abu Dhabi Commercial Bank"),
                    Bank(name="First Abu Dhabi Bank"),
                ]
            )
        if settings.seed_demo and db.get(CompanyProfile, 1) is None:
            db.add(
                CompanyProfile(
                    id=1,
                    name="Soft Tech Middle East LLC",
                    address="Unique Business Centre, Al Nahda Street, Al Qusais, Dubai, UAE, P.O Box: 98904",
                    trn="100318715800003",
                    email="Sales@softtech.Me",
                    website="Www.Softtech.Me",
                    phones="055 8 403588, 056 4126251, 050 2826318",
                    bank_beneficiary="SOFT TECH MIDDLE EAST LLC",
                    bank_account_no="000 33300 780 61",
                    bank_name="RAK Bank (UAE)",
                    bank_swift="NRAKAEAK",
                    bank_iban="AE510400000003330078061",
                    cheque_favour="Soft Tech Middle East LLC",
                    declaration=(
                        "We declare that this invoice shows the actual price of the "
                        "goods described and that all particulars are true and correct."
                    ),
                    signatory="For Soft Tech Middle East LLC",
                )
            )
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.secret_key == "change-me-in-production":
        raise RuntimeError(
            "SECRET_KEY is the well-known default value — refusing to start. "
            "Set a long random SECRET_KEY in .env (the installer does this for you)."
        )
    Base.metadata.create_all(bind=engine)
    # Lightweight migration for existing databases (no Alembic in this app).
    from sqlalchemy import inspect, text

    columns = {c["name"] for c in inspect(engine).get_columns("users")}
    if "token_version" not in columns:
        with engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
            )
    _seed()
    manager.set_loop(asyncio.get_running_loop())
    if settings.tally_enabled and settings.tally_poll_interval_seconds > 0:
        scheduler.add_job(
            _poll_job,
            "interval",
            seconds=settings.tally_poll_interval_seconds,
            id="tally_poll",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
            next_run_time=dt.datetime.now(dt.timezone.utc),
        )
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


_is_prod = settings.app_env == "production"
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
)

class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP limit: 300 requests/minute (health checks exempt)."""

    def __init__(self, app):
        super().__init__(app)
        self._hits: dict[str, deque] = {}

    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        bucket = self._hits.setdefault(key, deque())
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= 300:
            return JSONResponse(
                {"detail": "Too many requests. Slow down."}, status_code=429
            )
        bucket.append(now)
        return await call_next(request)


app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(customers.router)
app.include_router(items.router)
app.include_router(banks_router.router)
app.include_router(company_router.router)
app.include_router(vouchers.router)
app.include_router(sync_router.router)
app.include_router(users_router.router)
app.include_router(audit_router.router)
app.include_router(ws.router)


@app.get("/health", tags=["health"])
def health():
    return {
        "status": "ok",
        "tally_enabled": settings.tally_enabled,
        "tally_read_only": settings.tally_read_only,
    }
