import io
import re
from datetime import date as date_cls
from xml.sax.saxutils import escape

import defusedxml.ElementTree as ET

TALLY_VCHTYPE = {
    "sales_order": "Sales Order",
    "sales_invoice": "Sales",
    "receipt": "Receipt",
}

INTERNAL_VCHTYPE = {
    "sales": "sales_invoice",
    "sales invoice": "sales_invoice",
    "tax invoice": "sales_invoice",
    "sales order": "sales_order",
    "receipt": "receipt",
    "cash receipt": "receipt",
    "bank receipt": "receipt",
}

OBJECT_TAGS = {"LEDGER", "STOCKITEM", "VOUCHER", "GROUP"}


def _esc(value) -> str:
    # Escape quotes too: values are interpolated into XML attributes
    # (NAME="...", VCHTYPE="...", P="...") as well as element text.
    return escape(str(value), {'"': "&quot;", "'": "&apos;"})


def _fmt_date(value) -> str:
    if isinstance(value, date_cls):
        return value.strftime("%Y%m%d")
    text = str(value).strip()
    return text.replace("-", "")


def _fmt_amt(value) -> str:
    return f"{float(value):.2f}"


def _envelope(header: str, body: str, tdl: str = "") -> str:
    return (
        "<ENVELOPE>"
        f"<HEADER><TALLYREQUEST>{header}</TALLYREQUEST></HEADER>"
        f"{body}"
        f"{tdl}"
        "</ENVELOPE>"
    )


def _collection_export_envelope(collection_name: str, static_vars: str, tdl: str) -> str:
    return (
        "<ENVELOPE>"
        "<HEADER>"
        "<VERSION>1</VERSION>"
        "<TALLYREQUEST>Export</TALLYREQUEST>"
        "<TYPE>Collection</TYPE>"
        f"<ID>{_esc(collection_name)}</ID>"
        "</HEADER>"
        "<BODY><DESC>"
        f"{static_vars}"
        f"{tdl}"
        "</DESC></BODY>"
        "</ENVELOPE>"
    )


def _static_variables(company: str, from_date=None, to_date=None) -> str:
    parts = [f"<SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY>"]
    if from_date is not None:
        parts.append(f'<SVFROMDATE Type="Date">{_fmt_date(from_date)}</SVFROMDATE>')
    if to_date is not None:
        parts.append(f'<SVTODATE Type="Date">{_fmt_date(to_date)}</SVTODATE>')
    return "<STATICVARIABLES>" + "".join(parts) + "</STATICVARIABLES>"


def _export_body(report_name: str, static_vars: str) -> str:
    return (
        "<BODY><EXPORTDATA><REQUESTDESC>"
        f"<REPORTNAME>{_esc(report_name)}</REPORTNAME>"
        f"{static_vars}"
        "</REQUESTDESC></EXPORTDATA></BODY>"
    )


def _tdl(collection_name: str, obj_type: str, fetch: str, extra: str = "") -> str:
    return (
        "<TDL><TDLMESSAGE>"
        f'<COLLECTION NAME="{_esc(collection_name)}" ISMODIFY="No" ISFIXED="No" '
        'ISINITIALIZE="Yes" ISOPTION="No" ISINTERNAL="No">'
        f"<TYPE>{_esc(obj_type)}</TYPE>"
        f"<FETCH>{_esc(fetch)}</FETCH>"
        f"{extra}"
        "</COLLECTION>"
        "</TDLMESSAGE></TDL>"
    )


def build_ledger_export(
    company: str,
    collection: str = "AppSalesLedgers",
    safe: bool = True,
    trn_field: str = "VATTINNUMBER",
) -> str:
    # Detail fields for autofill, but NOT CLOSINGBALANCE in safe mode
    # (expensive per-ledger computation that hangs/crashes Tally on big
    # companies). The TRN storage field differs per company/add-on (see
    # tools/detect_trn_field.py); it is fetched alongside PARTYGSTIN.
    fields = ["NAME", "PARENT", "PARTYGSTIN", trn_field]
    if not safe:
        fields.append("CLOSINGBALANCE")
    fields += [
        "ADDRESS",
        "LEDGERPHONE",
        "LEDGERMOBILE",
        "CONTACTNAME",
        "EMAIL",
        "GUID",
        "MASTERID",
    ]
    fetch = ",".join(dict.fromkeys(fields))
    return _collection_export_envelope(
        collection,
        _static_variables(company),
        _tdl(collection, "Ledger", fetch),
    )


def build_item_export(
    company: str, collection: str = "AppSalesItems", safe: bool = True
) -> str:
    # Safe mode omits computed inventory valuation fields (CLOSINGBALANCE,
    # CLOSINGRATE, GSTHSNNAME) which are a primary trigger for TallyPrime
    # Memory Access Violation (MAV) crashes on StockItem collections.
    fetch = (
        "NAME,BASEUNITS,GUID,MASTERID"
        if safe
        else "NAME,PARENT,BASEUNITS,CLOSINGBALANCE,CLOSINGRATE,GSTHSNNAME,GUID,MASTERID"
    )
    return _collection_export_envelope(
        collection,
        _static_variables(company),
        _tdl(collection, "StockItem", fetch),
    )


def build_item_report_export(company: str) -> str:
    static_vars = (
        "<STATICVARIABLES>"
        f"<SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY>"
        "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
        "</STATICVARIABLES>"
    )
    return (
        "<ENVELOPE>"
        "<HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST>"
        "<TYPE>Data</TYPE><ID>List of Stock Items</ID></HEADER>"
        f"<BODY><DESC>{static_vars}</DESC></BODY>"
        "</ENVELOPE>"
    )


def build_voucher_export(
    company: str,
    from_date,
    to_date=None,
    collection: str = "AppSalesVouchers",
    light: bool = True,
) -> str:
    # light=True (the default) omits ALLINVENTORYENTRIES.LIST (the heaviest
    # field) to keep Tally's per-request memory bounded. The full pull still
    # captures order numbers from REFERENCE / inventory allocations.
    fetch = (
        "DATE,VOUCHERNUMBER,VOUCHERTYPENAME,PARTYLEDGERNAME,AMOUNT,"
        "MASTERID,ALTERID,GUID,NARRATION,REFERENCE"
        + ("" if light else ",ALLINVENTORYENTRIES.LIST")
    )
    return _collection_export_envelope(
        collection,
        _static_variables(company, from_date, to_date),
        _tdl(collection, "Voucher", fetch),
    )


def _inventory_line(
    line: dict, sales_ledger: str = "Sales", order_no: str = "", due_date=""
) -> str:
    qty = float(line.get("quantity") or 0)
    rate = float(line.get("rate") or 0)
    amount = line.get("amount")
    amount = float(amount) if amount is not None else qty * rate
    unit = line.get("unit") or "Nos"
    item = line.get("item_name", "")
    parts = [
        "<ALLINVENTORYENTRIES.LIST>",
        f"<STOCKITEMNAME>{_esc(item)}</STOCKITEMNAME>",
        "<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>",
        f"<RATE>{_fmt_amt(rate)}/{_esc(unit)}</RATE>",
        f"<AMOUNT>{_fmt_amt(amount)}</AMOUNT>",
        f"<ACTUALQTY>{_fmt_amt(qty)} {_esc(unit)}</ACTUALQTY>",
        f"<BILLEDQTY>{_fmt_amt(qty)} {_esc(unit)}</BILLEDQTY>",
        "<BATCHALLOCATIONS.LIST>",
        "<GODOWNNAME>Main Location</GODOWNNAME>",
        "<BATCHNAME>Primary Batch</BATCHNAME>",
        "<DESTINATIONGODOWNNAME>Main Location</DESTINATIONGODOWNNAME>",
        f"<ORDERNO>{_esc(order_no)}</ORDERNO>" if order_no else "",
        f'<ORDERDUEDATE P="{_esc(due_date)}">{_esc(due_date)}</ORDERDUEDATE>'
        if due_date
        else "",
        f"<AMOUNT>{_fmt_amt(amount)}</AMOUNT>",
        f"<ACTUALQTY>{_fmt_amt(qty)} {_esc(unit)}</ACTUALQTY>",
        f"<BILLEDQTY>{_fmt_amt(qty)} {_esc(unit)}</BILLEDQTY>",
        "</BATCHALLOCATIONS.LIST>",
        "<ACCOUNTINGALLOCATIONS.LIST>",
        f"<LEDGERNAME>{_esc(sales_ledger)}</LEDGERNAME>",
        "<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>",
        f"<AMOUNT>{_fmt_amt(amount)}</AMOUNT>",
        "</ACCOUNTINGALLOCATIONS.LIST>",
    ]
    parts.append("</ALLINVENTORYENTRIES.LIST>")
    return "".join(parts)


def _ledger_entry(
    name: str,
    is_debit: bool,
    signed_amount: float,
    tag: str = "ALLLEDGERENTRIES.LIST",
    party: bool = False,
    bill_no: str = "",
) -> str:
    parts = [
        f"<{tag}>",
        f"<LEDGERNAME>{_esc(name)}</LEDGERNAME>",
        f"<ISDEEMEDPOSITIVE>{'Yes' if is_debit else 'No'}</ISDEEMEDPOSITIVE>",
    ]
    if party:
        parts.append("<ISPARTYLEDGER>Yes</ISPARTYLEDGER>")
    parts.append(f"<AMOUNT>{_fmt_amt(signed_amount)}</AMOUNT>")
    if bill_no:
        parts.append(
            "<BILLALLOCATIONS.LIST>"
            f"<NAME>{_esc(bill_no)}</NAME>"
            "<BILLTYPE>New Ref</BILLTYPE>"
            f"<AMOUNT>{_fmt_amt(signed_amount)}</AMOUNT>"
            "</BILLALLOCATIONS.LIST>"
        )
    parts.append(f"</{tag}>")
    return "".join(parts)


def _ledger_block(voucher: dict, total: float, has_lines: bool = False) -> str:
    vtype = voucher["voucher_type"]
    party = voucher.get("party_name", "")
    bank = voucher.get("bank_ledger") or "Cash"
    if vtype in ("sales_invoice", "sales_order"):
        vat = float(voucher.get("vat_amount") or 0)
        vat_ledger = voucher.get("vat_ledger") or "VAT"
        sales = total - vat
        bill_no = ""
        if vtype == "sales_invoice":
            bill_no = str(
                voucher.get("voucher_number") or voucher.get("reference_no") or ""
            )
        entries = _ledger_entry(
            party,
            True,
            -total,
            tag="LEDGERENTRIES.LIST",
            party=True,
            bill_no=bill_no,
        )
        if not has_lines:
            entries += _ledger_entry(
                voucher.get("sales_ledger") or "Sales",
                False,
                sales,
                tag="LEDGERENTRIES.LIST",
            )
        if vat > 0:
            rate = voucher.get("vat_rate")
            rate_xml = ""
            if rate is not None:
                rate_xml = (
                    '<BASICRATEOFINVOICETAX.LIST TYPE="Number">'
                    f"<BASICRATEOFINVOICETAX>{_fmt_amt(rate)}</BASICRATEOFINVOICETAX>"
                    "</BASICRATEOFINVOICETAX.LIST><ROUNDTYPE/>"
                )
            entries += (
                "<LEDGERENTRIES.LIST>"
                f"{rate_xml}"
                f"<LEDGERNAME>{_esc(vat_ledger)}</LEDGERNAME>"
                "<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>"
                f"<AMOUNT>{_fmt_amt(vat)}</AMOUNT>"
                "</LEDGERENTRIES.LIST>"
            )
        return entries
    if vtype == "receipt":
        return _ledger_entry(bank, True, -total) + _ledger_entry(party, False, total)
    return _ledger_entry(party, True, -total) + _ledger_entry(
        voucher.get("sales_ledger") or "Sales", False, total
    )


def _bank_allocation(voucher: dict, total: float) -> str:
    if voucher.get("voucher_type") != "receipt":
        return ""
    txn = str(voucher.get("transaction_type") or "").strip().lower()
    if txn != "cheque":
        return ""
    cheque_date = voucher.get("cheque_date") or voucher.get("date")
    parts = [
        "<BANKALLOCATIONS.LIST>",
        f"<DATE>{_fmt_date(cheque_date)}</DATE>",
        f"<INSTRUMENTDATE>{_fmt_date(cheque_date)}</INSTRUMENTDATE>",
    ]
    bank_name = voucher.get("cheque_bank") or voucher.get("bank_ledger")
    if bank_name:
        parts.append(f"<BANKNAME>{_esc(bank_name)}</BANKNAME>")
    if voucher.get("cheque_no"):
        parts.append(
            f"<INSTRUMENTNUMBER>{_esc(voucher['cheque_no'])}</INSTRUMENTNUMBER>"
        )
    parts.append(f"<AMOUNT>{_fmt_amt(-total)}</AMOUNT>")
    parts.append("<TRANSACTIONTYPE>Cheque</TRANSACTIONTYPE>")
    parts.append("</BANKALLOCATIONS.LIST>")
    return "".join(parts)


def _view_for(vtype: str) -> str:
    if vtype in ("sales_invoice", "sales_order"):
        return "Invoice Voucher View"
    return "Accounting Voucher View"


def build_voucher_xml(voucher: dict, company: str) -> str:
    vtype = voucher["voucher_type"]
    tally_type = voucher.get("tally_voucher_type") or TALLY_VCHTYPE.get(vtype, "Sales")
    action = voucher.get("action", "Create")
    total = float(voucher.get("amount") or 0)
    lines = voucher.get("lines") or []
    view = _view_for(vtype)

    if vtype in ("sales_invoice", "sales_order"):
        if action == "Alter":
            vparts = [
                f'<VOUCHER VCHTYPE="{_esc(tally_type)}" ACTION="Alter" OBJVIEW="{_esc(view)}">'
            ]
        else:
            vparts = ["<VOUCHER>"]
    else:
        attrs = f'VCHTYPE="{_esc(tally_type)}" ACTION="{_esc(action)}"'
        vparts = [f"<VOUCHER {attrs}>"]
    if voucher.get("tally_master_id"):
        vparts.append(f"<MASTERID>{_esc(voucher['tally_master_id'])}</MASTERID>")
    if voucher.get("tally_guid"):
        vparts.append(f"<GUID>{_esc(voucher['tally_guid'])}</GUID>")
    if voucher.get("tally_alter_id"):
        vparts.append(f"<ALTERID>{_esc(voucher['tally_alter_id'])}</ALTERID>")

    vparts.append(f"<DATE>{_fmt_date(voucher['date'])}</DATE>")
    vparts.append(f"<VOUCHERTYPENAME>{_esc(tally_type)}</VOUCHERTYPENAME>")
    voucher_number = voucher.get("voucher_number")
    if vtype == "sales_order" and voucher_number:
        # Tally order numbers must be numeric ("Bad Order Number" otherwise);
        # send only the numeric suffix of our APP-##### numbers.
        match = re.search(r"(\d+)\s*$", str(voucher_number))
        if match:
            voucher_number = str(int(match.group(1)))
    if voucher_number:
        vparts.append(f"<VOUCHERNUMBER>{_esc(voucher_number)}</VOUCHERNUMBER>")
    party_name = voucher.get("party_name", "")
    vparts.append(f"<PARTYLEDGERNAME>{_esc(party_name)}</PARTYLEDGERNAME>")
    if vtype in ("sales_invoice", "sales_order"):
        vparts.append(f"<PARTYNAME>{_esc(party_name)}</PARTYNAME>")
    if voucher.get("party_gstin"):
        vparts.append(f"<PARTYGSTIN>{_esc(voucher['party_gstin'])}</PARTYGSTIN>")
    vparts.append(f"<PERSISTEDVIEW>{_esc(view)}</PERSISTEDVIEW>")
    if vtype in ("sales_invoice", "sales_order"):
        vparts.append("<ISINVOICE>Yes</ISINVOICE>")
        vparts.append(f"<OBJVIEW>{_esc(view)}</OBJVIEW>")
    if voucher.get("narration"):
        vparts.append(f"<NARRATION>{_esc(voucher['narration'])}</NARRATION>")
    reference_no = voucher.get("reference_no")
    if vtype == "sales_order" and not reference_no and voucher_number:
        # Tally also reads the order number from REFERENCE for sales orders.
        reference_no = voucher_number
    if reference_no:
        vparts.append(f"<REFERENCE>{_esc(reference_no)}</REFERENCE>")

    vparts.append(_ledger_block(voucher, total, has_lines=bool(lines)))
    if vtype == "receipt":
            alloc = _bank_allocation(voucher, total)
            if alloc:
                vparts.append(alloc)
    if vtype in ("sales_invoice", "sales_order") and lines:
        order_no = ""
        if vtype == "sales_order":
            # Must match the (numeric) voucher number sent above.
            order_no = str(voucher_number or "")
        due_date = ""
        if vtype == "sales_order":
            due_date = _fmt_date(
                voucher.get("due_date") or voucher.get("delivery_date") or voucher["date"]
            )
        for line in lines:
            vparts.append(
                _inventory_line(
                    line,
                    sales_ledger=voucher.get("sales_ledger") or "Sales",
                    order_no=order_no,
                    due_date=due_date,
                )
            )

    vparts.append("</VOUCHER>")

    if vtype in ("sales_invoice", "sales_order"):
        body = (
            "<BODY><DESC>"
            f"{_static_variables(company)}"
            "</DESC><DATA>"
            '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
            + "".join(vparts)
            + "</TALLYMESSAGE></DATA></BODY>"
        )
        return (
            "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Import</TALLYREQUEST>"
            "<TYPE>Data</TYPE><ID>Vouchers</ID></HEADER>"
            f"{body}</ENVELOPE>"
        )

    body = (
        "<BODY><IMPORTDATA><REQUESTDESC>"
        "<REPORTNAME>Vouchers</REPORTNAME>"
        f"{_static_variables(company)}"
        "</REQUESTDESC><REQUESTDATA>"
        '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
        + "".join(vparts)
        + "</TALLYMESSAGE></REQUESTDATA></IMPORTDATA></BODY>"
    )
    return _envelope("Import Data", body)


def build_ledger_create_xml(name: str, parent: str, company: str) -> str:
    body = (
        "<BODY><DESC>"
        f"{_static_variables(company)}"
        "</DESC><DATA>"
        '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
        f'<LEDGER NAME="{_esc(name)}" ACTION="Create">'
        f"<NAME>{_esc(name)}</NAME>"
        f"<PARENT>{_esc(parent)}</PARENT>"
        "</LEDGER>"
        "</TALLYMESSAGE></DATA></BODY>"
    )
    return (
        "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Import</TALLYREQUEST>"
        "<TYPE>Data</TYPE><ID>Ledgers</ID></HEADER>"
        f"{body}</ENVELOPE>"
    )


def build_ledger_alter_xml(
    name: str,
    parent: str,
    guid: str | None,
    fields: dict,
    company: str,
    trn_field: str = "VATTINNUMBER",
) -> str:
    parts = [
        f'<LEDGER NAME="{_esc(name)}" ACTION="Alter">',
        f"<NAME>{_esc(name)}</NAME>",
        f"<PARENT>{_esc(parent)}</PARENT>",
    ]
    if guid:
        parts.append(f"<GUID>{_esc(guid)}</GUID>")
    if fields.get("gstin"):
        parts.append(f"<PARTYGSTIN>{_esc(fields['gstin'])}</PARTYGSTIN>")
        if trn_field.upper() not in ("PARTYGSTIN",):
            parts.append(f"<{trn_field}>{_esc(fields['gstin'])}</{trn_field}>")
    address = fields.get("address")
    if address:
        lines = address.splitlines() or [address]
        parts.append("<ADDRESS.LIST>")
        for line in lines:
            parts.append(f"<STRING>{_esc(line)}</STRING>")
        parts.append("</ADDRESS.LIST>")
    if fields.get("phone"):
        parts.append(f"<LEDGERPHONE>{_esc(fields['phone'])}</LEDGERPHONE>")
    if fields.get("email"):
        parts.append(f"<EMAIL>{_esc(fields['email'])}</EMAIL>")
    if fields.get("contact_person"):
        parts.append(f"<CONTACTNAME>{_esc(fields['contact_person'])}</CONTACTNAME>")
    parts.append("</LEDGER>")
    body = (
        "<BODY><DESC>"
        f"{_static_variables(company)}"
        "</DESC><DATA>"
        '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
        + "".join(parts)
        + "</TALLYMESSAGE></DATA></BODY>"
    )
    return (
        "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Import</TALLYREQUEST>"
        "<TYPE>Data</TYPE><ID>Ledgers</ID></HEADER>"
        f"{body}</ENVELOPE>"
    )


def build_delete_voucher_xml(voucher: dict, company: str) -> str:
    tally_type = voucher.get("tally_voucher_type") or TALLY_VCHTYPE.get(
        voucher["voucher_type"], "Sales"
    )
    vparts = [
        f'<VOUCHER VCHTYPE="{_esc(tally_type)}" ACTION="Delete">',
    ]
    if voucher.get("tally_master_id"):
        vparts.append(f"<MASTERID>{_esc(voucher['tally_master_id'])}</MASTERID>")
    if voucher.get("tally_guid"):
        vparts.append(f"<GUID>{_esc(voucher['tally_guid'])}</GUID>")
    if voucher.get("tally_alter_id"):
        vparts.append(f"<ALTERID>{_esc(voucher['tally_alter_id'])}</ALTERID>")
    if voucher.get("date"):
        vparts.append(f"<DATE>{_fmt_date(voucher['date'])}</DATE>")
    vparts.append(f"<VOUCHERTYPENAME>{_esc(tally_type)}</VOUCHERTYPENAME>")
    if voucher.get("voucher_number"):
        vparts.append(f"<VOUCHERNUMBER>{_esc(voucher['voucher_number'])}</VOUCHERNUMBER>")
    if voucher.get("party_name"):
        vparts.append(f"<PARTYLEDGERNAME>{_esc(voucher['party_name'])}</PARTYLEDGERNAME>")
    vparts.append("</VOUCHER>")
    body = (
        "<BODY><IMPORTDATA><REQUESTDESC>"
        "<REPORTNAME>Vouchers</REPORTNAME>"
        f"{_static_variables(company)}"
        "</REQUESTDESC><REQUESTDATA>"
        '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
        + "".join(vparts)
        + "</TALLYMESSAGE></REQUESTDATA></IMPORTDATA></BODY>"
    )
    return _envelope("Import Data", body)


def _element_to_dict(el: ET.Element) -> dict:
    result: dict = dict(el.attrib)
    for child in el:
        if list(child):
            key = child.tag
            sub = _element_to_dict(child)
            if key.endswith(".LIST"):
                result.setdefault(key, []).append(sub)
            else:
                result.setdefault(key, sub)
        else:
            text = (child.text or "").strip()
            if text:
                result[child.tag] = text
    return result


_INVALID_CHAR_REFS = re.compile(r"&#(?:x[0-9a-fA-F]+|\d+);")


def _sanitize_xml(xml_text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        ref = match.group(0)
        try:
            code = (
                int(ref[3:-1], 16)
                if ref[2] in ("x", "X")
                else int(ref[2:-1])
            )
        except ValueError:
            return ""
        if (
            code in (0x9, 0xA, 0xD)
            or 0x20 <= code <= 0xD7FF
            or 0xE000 <= code <= 0xFFFD
            or 0x10000 <= code <= 0x10FFFF
        ):
            return ref
        return ""

    return _INVALID_CHAR_REFS.sub(_repl, xml_text)


def parse_objects(xml_text: str) -> list[dict]:
    objects: list[dict] = []
    try:
        for event, el in ET.iterparse(
            io.StringIO(_sanitize_xml(xml_text)), events=("end",)
        ):
            if el.tag in OBJECT_TAGS and len(list(el)) > 0:
                objects.append(_element_to_dict(el))
                el.clear()
    except (ET.ParseError, ValueError):
        return []
    return objects


def parse_import_counts(xml_text: str) -> dict[str, int]:
    """Counters Tally returns for an import (CREATED / ALTERED / DELETED /
    IGNORED / ERRORS / EXCEPTIONS). An ignored voucher produces no LINEERROR,
    so without these a silent Tally rejection looks like success."""
    counts: dict[str, int] = {}
    try:
        root = ET.fromstring(_sanitize_xml(xml_text))
    except (ET.ParseError, ValueError):
        return counts
    for tag in ("CREATED", "ALTERED", "DELETED", "IGNORED", "ERRORS", "EXCEPTIONS"):
        el = root.find(".//" + tag)
        if el is None or not (el.text or "").strip():
            continue
        try:
            counts[tag] = int(float(el.text.strip()))
        except ValueError:
            continue
    return counts


def parse_errors(xml_text: str) -> list[str]:
    errors = []
    try:
        for _event, el in ET.iterparse(
            io.StringIO(_sanitize_xml(xml_text)), events=("end",)
        ):
            if el.tag in ("LINEERROR", "ERROR"):
                text = " ".join(el.itertext()).strip()
                if text:
                    errors.append(text)
                el.clear()
            elif el.tag in ("ERRORS", "EXCEPTIONS"):
                text = " ".join(el.itertext()).strip()
                try:
                    count = int(float(text)) if text else 0
                except ValueError:
                    count = 0
                if count > 0:
                    errors.append(f"{el.tag}={text}")
                el.clear()
    except (ET.ParseError, ValueError):
        return [xml_text[:500] or "Unparseable Tally response"]
    return errors
