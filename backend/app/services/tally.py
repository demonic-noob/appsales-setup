import datetime as dt
import os
import tempfile
import threading
import time

import httpx

from ..config import settings
from . import tally_xml

# TallyPrime's HTTP server processes one request at a time. Overlapping
# requests (background push + manual sync + reconcile export) make Tally
# crash with a "memory access violation". Serialize ALL Tally HTTP calls
# process-wide — every TallyClient instance shares this lock.
_TALLY_LOCK = threading.Lock()

# Pacing + MAV circuit breaker (defense in depth against Tally crashes):
# _MIN_GAP_SECONDS keeps successive requests from being back-to-back;
# if Tally ever reports a memory-access violation we stop calling it for
# _MAV_COOLDOWN_SECONDS (it may be about to die / be restarting) instead
# of hammering a crashing process. Connection errors do NOT trip the
# breaker (Tally legitimately offline must retry soon after it returns).
_MIN_GAP_SECONDS = 0.15
_MAV_COOLDOWN_SECONDS = 30.0
_state_lock = threading.Lock()
_last_call_end = 0.0
_mav_until = 0.0


def _pace_and_check_breaker() -> None:
    global _last_call_end
    with _state_lock:
        now = time.monotonic()
        if now < _mav_until:
            raise TallyError(
                "Tally reported a memory access violation — cooling down, "
                "not calling Tally for a few seconds"
            )
        gap = _MIN_GAP_SECONDS - (now - _last_call_end)
    if gap > 0:
        time.sleep(gap)


def _note_call_end(text: str = "") -> None:
    global _last_call_end, _mav_until
    with _state_lock:
        _last_call_end = time.monotonic()
        if "memory access" in text.lower():
            _mav_until = _last_call_end + _MAV_COOLDOWN_SECONDS


def _acquire_file_lock():
    """Cross-process lock: even two backend processes on the same machine
    must not talk to Tally at the same time (overlapping requests are a
    classic memory-access-violation trigger)."""
    path = os.path.join(tempfile.gettempdir(), "appsales-tally.lock")
    handle = open(path, "a+b")
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    return handle
                except OSError:
                    time.sleep(0.1)
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        return handle
    except BaseException:
        handle.close()
        raise


def _release_file_lock(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


class TallyError(Exception):
    pass


def _parse_tally_date(value) -> dt.date | None:
    if value is None:
        return None
    text = str(value).strip()
    for fmt in ("%Y%m%d", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


class TallyClient:
    def __init__(
        self,
        base_url: str | None = None,
        company: str | None = None,
        # Generous read timeout: big exports can take >30s on a real
        # company. Timing out early is worse than waiting — Tally keeps
        # processing the abandoned request, and the next one piles onto a
        # still-busy Tally (another MAV trigger).
        timeout: float = 120.0,
    ):
        self.base_url = (base_url or settings.tally_base_url).rstrip("/")
        self.company = company if company is not None else settings.tally_company
        self.timeout = timeout

    def _post(self, xml: str) -> str:
        if not self.company or not self.company.strip():
            raise TallyError(
                "TALLY_COMPANY is empty; set it to the company name loaded in Tally"
            )
        with _TALLY_LOCK:
            file_lock = _acquire_file_lock()
            try:
                _pace_and_check_breaker()
                try:
                    text = self._post_locked(xml)
                except Exception:
                    _note_call_end()
                    raise
                _note_call_end(text)
                return text
            finally:
                _release_file_lock(file_lock)

    def _post_locked(self, xml: str) -> str:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                with client.stream(
                    "POST",
                    self.base_url,
                    content=xml.encode("utf-8"),
                    headers={
                        "Content-Type": "text/xml; charset=utf-8",
                        "Connection": "close",
                    },
                ) as response:
                    response.raise_for_status()
                    chunks: list[bytes] = []
                    size = 0
                    too_large = False
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > settings.tally_max_response_bytes:
                            # Keep draining so Tally finishes writing and
                            # closes the request cleanly (aborting mid-
                            # response can crash its HTTP server), but stop
                            # buffering. Raise once the stream is done.
                            too_large = True
                            chunks.clear()
                            continue
                        if not too_large:
                            chunks.append(chunk)
                    if too_large:
                        raise TallyError(
                            "Tally response too large; reduce the number of "
                            "stock items or raise TALLY_MAX_RESPONSE_BYTES"
                        )
                    return b"".join(chunks).decode("utf-8", "replace")
        except httpx.HTTPError as exc:
            raise TallyError(f"Tally request failed: {exc}") from exc

    def _export(self, xml: str) -> list[dict]:
        text = self._post(xml)
        errors = tally_xml.parse_errors(text)
        if errors:
            raise TallyError("; ".join(errors))
        if "memory access" in text.lower():
            raise TallyError(
                "Tally reported a memory access error while exporting; "
                "update Tally and retry with fewer records"
            )
        return tally_xml.parse_objects(text)

    def _import(self, xml: str) -> str:
        text = self._post(xml)
        errors = tally_xml.parse_errors(text)
        if errors:
            raise TallyError("; ".join(errors))
        counts = tally_xml.parse_import_counts(text)
        if counts.get("IGNORED", 0) > 0:
            raise TallyError(
                "Tally ignored the voucher (check voucher type, date/period, "
                "party ledger and stock items)"
            )
        if "memory access" in text.lower():
            raise TallyError(
                "Tally reported a memory access error while importing; "
                "cooling down before retrying"
            )
        return text

    def get_ledgers(self) -> list[dict]:
        return self._export(
            tally_xml.build_ledger_export(
                self.company,
                safe=settings.tally_ledger_safe_fetch,
                trn_field=settings.tally_trn_field,
            )
        )

    def get_items(self) -> list[dict]:
        requests = [
            tally_xml.build_item_export(
                self.company, safe=settings.tally_item_safe_fetch
            ),
            tally_xml.build_item_report_export(self.company),
        ]
        first_error: TallyError | None = None
        for xml in requests:
            try:
                items = self._export(xml)
                if items:
                    return items
            except TallyError as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error
        return []

    def get_vouchers(
        self,
        from_date: dt.date,
        to_date: dt.date | None = None,
        light: bool = True,
    ) -> list[dict]:
        # Chunk long ranges into 7-day windows: one giant export (e.g. 30
        # days incl. ALLINVENTORYENTRIES.LIST) can exhaust Tally's memory
        # and crash it with a memory-access violation. Smaller requests
        # keep per-request memory bounded.
        end = to_date or from_date
        results: list[dict] = []
        window_start = from_date
        while window_start <= end:
            window_end = min(window_start + dt.timedelta(days=6), end)
            entries = self._export(
                tally_xml.build_voucher_export(
                    self.company, window_start, window_end, light=light
                )
            )
            for entry in entries:
                parsed = _parse_tally_date(entry.get("DATE"))
                if parsed is None or window_start <= parsed <= window_end:
                    results.append(entry)
            window_start = window_end + dt.timedelta(days=1)
        return results

    def _ensure_writable(self) -> None:
        if settings.tally_read_only:
            raise TallyError("Tally is in read-only mode; writes are disabled")

    def create_ledger(self, name: str, parent: str) -> str:
        self._ensure_writable()
        return self._import(tally_xml.build_ledger_create_xml(name, parent, self.company))

    def alter_ledger(
        self, name: str, parent: str, guid: str | None, fields: dict
    ) -> str:
        self._ensure_writable()
        return self._import(
            tally_xml.build_ledger_alter_xml(
                name, parent, guid, fields, self.company, settings.tally_trn_field
            )
        )

    def push_voucher(self, voucher: dict) -> str:
        self._ensure_writable()
        return self._import(tally_xml.build_voucher_xml(voucher, self.company))

    def delete_voucher(self, voucher: dict) -> str:
        self._ensure_writable()
        return self._import(tally_xml.build_delete_voucher_xml(voucher, self.company))
