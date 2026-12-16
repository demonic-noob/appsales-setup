"""Detect which Tally ledger field holds the party TRN for a company.

Different companies/add-ons store TRN in different fields
(PARTYGSTIN, VATTINNUMBER, a TDL UDF, ...). This tool:

1. Extracts candidate field names from any TDL files you pass
   (e.g. the add-on behind an "Update Party TRN" screen).
2. Probes each candidate against the live Tally company and
   reports which ones actually contain values.

Usage:
    python tools/detect_trn_field.py [path/to/addon.tdl ...]
    TALLY_COMPANY="My Company" TALLY_BASE_URL=http://localhost:9000 \
        python tools/detect_trn_field.py [path/to/addon.tdl ...]

Then set the winner in .env:  TALLY_TRN_FIELD=<WINNER>
If nothing matches, fall back to tools/import_trn.py (CSV import)
or typing TRNs in the app's customer edit screen.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

DEFAULT_CANDIDATES = [
    "PARTYGSTIN",
    "VATTINNUMBER",
    "GSTIN",
    "LEDGERGSTIN",
    "PANGSTIN",
    "PARTYTRN",
    "TRN",
    "VATINNUMBER",
    "VATNUMBER",
    "TAXREGISTRATIONNUMBER",
    "REGISTRATIONNUMBER",
]


def candidates_from_tdl(paths: list[str]) -> list[str]:
    found: list[str] = []
    pattern = re.compile(r"\$([A-Za-z][A-Za-z0-9_]*?(?:TRN|GSTIN|TINNUMBER)[A-Za-z0-9_]*)", re.I)
    for path in paths:
        try:
            text = open(path, encoding="utf-8", errors="ignore").read()
        except OSError as exc:
            print(f"warning: cannot read {path}: {exc}", file=sys.stderr)
            continue
        for match in pattern.finditer(text):
            name = match.group(1).upper()
            if name not in found:
                found.append(name)
    return found


def probe(client, field: str) -> int:
    from app.services.tally_xml import (
        _collection_export_envelope,
        _static_variables,
        _tdl,
        parse_objects,
    )

    xml = _collection_export_envelope(
        "AppSalesLedgers",
        _static_variables(client.company),
        _tdl("AppSalesLedgers", "Ledger", f"NAME,{field},GUID"),
    )
    objects = parse_objects(client._post(xml))
    return sum(1 for o in objects if o.get(field))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    kwargs = {}
    for a in sys.argv[1:]:
        if a.startswith("--company="):
            kwargs["company"] = a.split("=", 1)[1]
        elif a.startswith("--base-url="):
            kwargs["base_url"] = a.split("=", 1)[1]

    from app.services.tally import TallyClient

    client = TallyClient(**kwargs) if kwargs else TallyClient()
    print(f"company={client.company!r} tally={client.base_url}")

    candidates = candidates_from_tdl(args) + [
        c for c in DEFAULT_CANDIDATES if c not in candidates_from_tdl(args)
    ]
    seen: list[str] = []
    for c in candidates:
        if c not in seen:
            seen.append(c)

    winner = None
    for field in seen:
        try:
            count = probe(client, field)
        except Exception as exc:
            print(f"{field}: error ({exc})")
            continue
        print(f"{field}: {count} ledgers with values")
        if count and winner is None:
            winner = field
    if winner:
        print(f"\nWINNER: {winner}")
        print(f"Set in .env: TALLY_TRN_FIELD={winner}")
        return 0
    print("\nNo field with values found.")
    print("Fallbacks: export the TRN screen to CSV -> tools/import_trn.py,")
    print("or type TRNs in the app's customer edit screen.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
