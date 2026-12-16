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
                    bank_beneficiary="",
                    bank_account_no="",
                    bank_name="",
                    bank_swift="",
                    bank_iban="",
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
        if settings.trusted_proxy and request.headers.get("CF-Connecting-IP"):
            key = request.headers["CF-Connecting-IP"]
        else:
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
        if len(self._hits) > 10000:
            for stale in [k for k, v in self._hits.items() if not v or now - v[-1] > 60]:
                self._hits.pop(stale, None)
        return await call_next(request)


if _is_prod and settings.cors_origin_list == ["*"]:
    raise RuntimeError("CORS_ORIGINS=* is not allowed in production")

class BodySizeMiddleware:
    """Pure-ASGI body cap: counts streamed bytes (chunked-safe), 413 over 1 MB."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        body = b""
        while True:
            message = await receive()
            if message["type"] == "http.request":
                body += message.get("body", b"")
                if len(body) > 1_000_000:
                    response = JSONResponse({"detail": "Request too large"}, status_code=413)
                    await response(scope, receive, send)
                    return
                if not message.get("more_body", False):
                    break
            else:
                break

        async def replay():
            return {"type": "http.request", "body": body}

        await self.app(scope, replay, send)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodySizeMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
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
    # Minimal public response — deployment details stay behind auth.
    return {"status": "ok"}
