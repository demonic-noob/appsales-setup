"""Mock Tally Prime HTTP/XML server for local testing.

Speaks enough of Tally's port-9000 protocol to exercise the backend:
  - Export Data  -> returns ledgers, stock items, vouchers
  - Import Data  -> accepts Create / Alter / Delete vouchers

Run standalone:  python tools/mock_tally.py --port 9000
"""
import argparse
import datetime as dt
import threading
import defusedxml.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape


def _num(value) -> float:
    try:
        return float(str(value).replace(",", "").strip() or 0)
    except (TypeError, ValueError):
        return 0.0


def _total(voucher: ET.Element) -> float:
    credits = []
    for tag in ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST"):
        for entry in voucher.iter(tag):
            deemed = (entry.findtext("ISDEEMEDPOSITIVE") or "").strip().lower()
            if deemed == "no":
                credits.append(abs(_num(entry.findtext("AMOUNT"))))
    inventory = [
        abs(_num(e.findtext("AMOUNT")))
        for tag in ("INVENTORYENTRIES.LIST", "ALLINVENTORYENTRIES.LIST")
        for e in voucher.iter(tag)
    ]
    return sum(credits) + sum(inventory)


class Store:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self._id = 1000
        today = dt.date.today().strftime("%Y%m%d")
        self.ledgers = [
            {"NAME": "Demo Traders", "PARENT": "Sundry Debtors", "PARTYGSTIN": "27ABCDE1234F1Z5", "CLOSINGBALANCE": "12500.00", "LEDGERPHONE": "9876543210", "EMAIL": "demo@traders.ae", "CONTACTNAME": "Ramesh", "ADDRESS": "12 Market Road, Deira, Dubai"},
            {"NAME": "Sharma Stores", "PARENT": "Sundry Debtors", "PARTYGSTIN": "07PQRSX5678L1Z2", "CLOSINGBALANCE": "4200.00", "LEDGERPHONE": "9812345678", "EMAIL": "sharma@stores.ae", "CONTACTNAME": "Anil Sharma", "ADDRESS": "Shop 4, Al Quoz, Dubai"},
            {"NAME": "Krishna Enterprises", "PARENT": "Sundry Debtors", "PARTYGSTIN": "", "CLOSINGBALANCE": "0", "LEDGERPHONE": "9900112233", "EMAIL": "", "CONTACTNAME": "Krishna"},
            {"NAME": "Cash", "PARENT": "Cash-in-Hand", "PARTYGSTIN": "", "CLOSINGBALANCE": "50000", "LEDGERPHONE": ""},
            {"NAME": "RAK Bank", "PARENT": "Bank Accounts", "CLOSINGBALANCE": "150000", "EMAIL": ""},
            {"NAME": "Emirates NBD", "PARENT": "Bank Accounts", "CLOSINGBALANCE": "80000", "EMAIL": ""},
            {"NAME": "Mashreq Bank", "PARENT": "Bank Accounts", "CLOSINGBALANCE": "25000", "EMAIL": ""},
            {"NAME": "Sales @ 5%", "PARENT": "Sales Accounts", "GUID": "guid-sales-5"},
            {"NAME": "Sales @ 0%", "PARENT": "Sales Accounts", "GUID": "guid-sales-0"},
        ]
        self.items = [
            {"NAME": "Widget A", "BASEUNITS": "Nos", "CLOSINGBALANCE": "500", "CLOSINGRATE": "100.00", "GSTHSNNAME": "8479"},
            {"NAME": "Widget B", "BASEUNITS": "Nos", "CLOSINGBALANCE": "200", "CLOSINGRATE": "250.00", "GSTHSNNAME": "8479"},
            {"NAME": "Gadget Pro", "BASEUNITS": "Nos", "CLOSINGBALANCE": "40", "CLOSINGRATE": "1500.00", "GSTHSNNAME": "8517"},
        ]
        self.vouchers = [
            {
                "GUID": "guid-existing-1",
                "MASTERID": "1",
                "ALTERID": "1",
                "DATE": today,
                "VOUCHERNUMBER": "TALLY-1",
                "VOUCHERTYPENAME": "Sales",
                "PARTYLEDGERNAME": "Demo Traders",
                "AMOUNT": "2000.00",
            }
        ]

    def next_id(self) -> int:
        self._id += 1
        return self._id


def _to_xml(tag: str, data: dict) -> str:
    inner = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in data.items())
    return f"<{tag}>{inner}</{tag}>"


def _export(root: ET.Element, store: Store) -> str:
    obj_type = (root.findtext(".//TDL/TDLMESSAGE/COLLECTION/TYPE") or "").strip()
    report_id = (root.findtext(".//HEADER/ID") or "").strip()
    with store.lock:
        if obj_type == "Ledger":
            objects = [_to_xml("LEDGER", row) for row in store.ledgers]
        elif obj_type == "StockItem" or report_id == "List of Stock Items":
            objects = [_to_xml("STOCKITEM", row) for row in store.items]
        elif obj_type == "Voucher":
            objects = [_to_xml("VOUCHER", row) for row in store.vouchers]
        else:
            objects = []
    return (
        "<ENVELOPE><BODY><DATA><COLLECTION>"
        + "".join(objects)
        + "</COLLECTION></DATA></BODY></ENVELOPE>"
    )


def _import(root: ET.Element, store: Store) -> str:
    with store.lock:
        for voucher in root.iter("VOUCHER"):
            action = (voucher.get("ACTION") or "Create").strip().lower()
            master = (voucher.findtext("MASTERID") or "").strip()
            if action in ("delete", "cancel"):
                store.vouchers = [v for v in store.vouchers if str(v.get("MASTERID")) != master]
                continue

            vtype = (voucher.get("VCHTYPE") or voucher.findtext("VOUCHERTYPENAME") or "").strip()
            row = {
                "DATE": (voucher.findtext("DATE") or "").strip(),
                "VOUCHERNUMBER": (voucher.findtext("VOUCHERNUMBER") or "").strip(),
                "VOUCHERTYPENAME": vtype,
                "PARTYLEDGERNAME": (voucher.findtext("PARTYLEDGERNAME") or "").strip(),
                "NARRATION": (voucher.findtext("NARRATION") or "").strip(),
                "AMOUNT": f"{_total(voucher):.2f}",
            }
            if action == "alter" and master and any(str(v.get("MASTERID")) == master for v in store.vouchers):
                for existing in store.vouchers:
                    if str(existing.get("MASTERID")) == master:
                        existing.update(row)
                continue

            new_id = store.next_id()
            row["GUID"] = f"guid-{new_id}"
            row["MASTERID"] = str(new_id)
            row["ALTERID"] = "1"
            if not row["VOUCHERNUMBER"]:
                row["VOUCHERNUMBER"] = f"AUTO-{new_id}"
            store.vouchers.append(row)
    return (
        "<ENVELOPE><BODY><DATA><RESPONSE>"
        "<CREATED>1</CREATED>"
        "</RESPONSE></DATA></BODY></ENVELOPE>"
    )


def make_handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 10 * 1024 * 1024:
                self._reply("<ENVELOPE><BODY><RESPONSE><LINEERROR>Too large</LINEERROR></RESPONSE></BODY></ENVELOPE>", status=413)
                return
            body = self.rfile.read(length).decode("utf-8", "ignore")
            try:
                root = ET.fromstring(body)
            except Exception:
                self._reply("<ENVELOPE><BODY><RESPONSE><LINEERROR>Bad XML</LINEERROR></RESPONSE></BODY></ENVELOPE>")
                return
            request = (root.findtext(".//TALLYREQUEST") or "").strip()
            if request in ("Export", "Export Data"):
                response = _export(root, store)
            elif request in ("Import", "Import Data"):
                response = _import(root, store)
            else:
                response = "<ENVELOPE><BODY><DATA></DATA></BODY></ENVELOPE>"
            self._reply(response)

        def _reply(self, text: str, status: int = 200) -> None:
            data = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def make_server(port: int = 9000, store: Store | None = None):
    store = store or Store()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(store))
    return httpd, store


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()
    httpd, _ = make_server(args.port)
    print(f"Mock Tally listening on http://127.0.0.1:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
