"""Import party TRNs into the backend database.

For companies whose TRN lives in a Tally add-on (e.g. the
"Update Party TRN" screen) instead of a standard ledger field:
export that screen to CSV in Tally (E: Export), then run:

    python tools/import_trn.py path/to/trn-export.csv [path/to/dev.db]

Column headers are detected flexibly (Particulars/Name, TRN/GSTIN/...).
Matching is by trimmed, case-insensitive customer name.
"""
import csv
import sqlite3
import sys

NAME_HEADERS = ("particulars", "name", "customer", "party", "ledger", "customer name")
TRN_HEADERS = ("trn", "gstin", "partytrn", "partygstin", "vatinnumber", "vatnumber", "tin")


def _pick(headers: list[str], candidates: tuple[str, ...]) -> int | None:
    lowered = [(h or "").strip().lower() for h in headers]
    for cand in candidates:
        for i, h in enumerate(lowered):
            if h == cand or cand in h:
                return i
    return None


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: import_trn.py <export.csv> [db_path]")
        return 2
    csv_path = sys.argv[1]
    db_path = sys.argv[2] if len(sys.argv) > 2 else "dev.db"

    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.reader(fh) if any((c or "").strip() for c in r)]
    if not rows:
        print("empty csv")
        return 1
    header = rows[0]
    name_idx = _pick(header, NAME_HEADERS)
    trn_idx = _pick(header, TRN_HEADERS)
    if name_idx is None or trn_idx is None:
        print(f"could not detect columns from header: {header}")
        return 1

    con = sqlite3.connect(db_path)
    customers = {
        (name or "").strip().lower(): cid
        for cid, name in con.execute("select id, name from customers")
    }
    updated = 0
    unmatched = []
    for row in rows[1:]:
        if len(row) <= max(name_idx, trn_idx):
            continue
        name = (row[name_idx] or "").strip()
        trn = (row[trn_idx] or "").strip()
        if not name or not trn:
            continue
        cid = customers.get(name.lower())
        if cid is None:
            unmatched.append(name)
            continue
        con.execute("update customers set gstin=? where id=?", (trn, cid))
        updated += 1
    con.commit()
    print(f"updated TRN for {updated} customers")
    if unmatched:
        print(f"no matching customer for {len(unmatched)} rows, e.g. {unmatched[:5]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
