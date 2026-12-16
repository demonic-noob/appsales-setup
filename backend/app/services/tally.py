import datetime as dt

import httpx

from ..config import settings
from . import tally_xml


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
        timeout: float = 30.0,
    ):
        self.base_url = (base_url or settings.tally_base_url).rstrip("/")
        self.company = company if company is not None else settings.tally_company
        self.timeout = timeout

    def _post(self, xml: str) -> str:
        if not self.company or not self.company.strip():
            raise TallyError(
                "TALLY_COMPANY is empty; set it to the company name loaded in Tally"
            )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                with client.stream(
                    "POST",
                    self.base_url,
                    content=xml.encode("utf-8"),
                    headers={"Content-Type": "text/xml; charset=utf-8"},
                ) as response:
                    response.raise_for_status()
                    chunks: list[bytes] = []
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > settings.tally_max_response_bytes:
                            raise TallyError(
                                "Tally response too large; reduce the number of "
                                "stock items or raise TALLY_MAX_RESPONSE_BYTES"
                            )
                        chunks.append(chunk)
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

    def get_vouchers(self, from_date: dt.date, to_date: dt.date | None = None) -> list[dict]:
        vouchers = self._export(
            tally_xml.build_voucher_export(self.company, from_date, to_date)
        )
        start = from_date
        end = to_date or from_date
        filtered = []
        for entry in vouchers:
            parsed = _parse_tally_date(entry.get("DATE"))
            if parsed is None or start <= parsed <= end:
                filtered.append(entry)
        return filtered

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
