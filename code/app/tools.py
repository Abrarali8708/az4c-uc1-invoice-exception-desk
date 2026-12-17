"""Tools: the only way agents read data. Each returns a dict and never raises.

Tables come from data/ap.sqlite; documents from docs/. On a missing record a tool returns
{"error": "..."} so the caller can decide what that means (policy 6.3: never assume a record).
"""
import re
import sqlite3
from datetime import date, datetime
from functools import wraps

from . import config


def _connect():
    path = config.data_dir() / "data" / "ap.sqlite"
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # read-only: never change source data
    con.row_factory = sqlite3.Row
    return con


def tool(fn):
    """Wrap a tool so any exception becomes an error dict instead of crashing the run."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            return {"error": f"{fn.__name__} failed: {type(e).__name__}: {e}"}
    wrapper.is_tool = True
    return wrapper


def _one(sql, args):
    with _connect() as con:
        row = con.execute(sql, args).fetchone()
    return dict(row) if row else None


def _all(sql, args):
    with _connect() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


@tool
def get_invoice(invoice_id: str) -> dict:
    row = _one("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
    return row or {"error": f"invoice {invoice_id} not found"}


@tool
def get_invoice_lines(invoice_id: str) -> dict:
    rows = _all("SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY line_no", (invoice_id,))
    return {"lines": rows} if rows else {"error": f"no lines for invoice {invoice_id}"}


@tool
def get_vendor(vendor_id: str) -> dict:
    row = _one("SELECT * FROM vendors WHERE vendor_id = ?", (vendor_id,))
    return row or {"error": f"vendor {vendor_id} not found"}


@tool
def get_po(po_id: str) -> dict:
    row = _one("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,))
    return row or {"error": f"PO {po_id} not found"}


@tool
def get_po_lines(po_id: str) -> dict:
    rows = _all("SELECT * FROM po_lines WHERE po_id = ? ORDER BY line_no", (po_id,))
    return {"lines": rows} if rows else {"error": f"no lines for PO {po_id}"}


@tool
def get_grns_for_po(po_id: str) -> dict:
    grns = _all("SELECT * FROM goods_receipts WHERE po_id = ? ORDER BY received_date", (po_id,))
    if not grns:
        return {"error": f"no goods receipt recorded for PO {po_id}"}
    for g in grns:
        g["lines"] = _all("SELECT * FROM grn_lines WHERE grn_id = ? ORDER BY po_line_no", (g["grn_id"],))
    return {"grns": grns}


@tool
def get_item(item_code: str) -> dict:
    row = _one("SELECT * FROM items WHERE item_code = ?", (item_code,))
    return row or {"error": f"item {item_code} not found"}


def normalise_invoice_no(no: str) -> str:
    """Policy 4.1: ignore spaces, dashes, slashes and capital letters."""
    return re.sub(r"[\s\-/]", "", (no or "")).lower()


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


@tool
def find_possible_duplicates(invoice_id: str) -> dict:
    """Invoices already in our books from the same vendor for the same total (policy 4.1)."""
    inv = _one("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
    if not inv:
        return {"error": f"invoice {invoice_id} not found"}
    others = _all(
        "SELECT i.*, p.payment_id, p.paid_on FROM invoices i "
        "LEFT JOIN payments p ON p.invoice_id = i.invoice_id "
        "WHERE i.vendor_id = ? AND i.invoice_id <> ? AND ABS(i.total - ?) < 0.005",
        (inv["vendor_id"], invoice_id, inv["total"]),
    )
    matches = []
    for o in others:
        same_no = normalise_invoice_no(o["vendor_invoice_no"]) == normalise_invoice_no(inv["vendor_invoice_no"])
        days = abs((_d(o["invoice_date"]) - _d(inv["invoice_date"])).days)
        # "already in our books": the other one was paid, or was recorded before this one
        earlier = o["payment_id"] is not None or (o["invoice_date"], o["invoice_id"]) < (inv["invoice_date"], inv["invoice_id"])
        if earlier and (same_no or days <= config.DUPLICATE_DAYS):
            matches.append({
                "invoice_id": o["invoice_id"], "vendor_invoice_no": o["vendor_invoice_no"],
                "invoice_date": o["invoice_date"], "total": o["total"],
                "payment_id": o["payment_id"], "paid_on": o["paid_on"],
                "same_invoice_no": same_no, "days_apart": days,
            })
    return {"candidates_checked": len(others), "duplicates": matches}


AGREEMENT_ROW = re.compile(r"^\|\s*(IT-\d+)\s*\|\s*([^|]*)\|\s*₹?\s*([\d,]+\.?\d*)\s*\|\s*([^|]+)\|", re.M)


@tool
def get_vendor_agreement(vendor_id: str) -> dict:
    """Parse docs/vendor_agreements/<vendor_id>.md into structured price revisions."""
    path = config.data_dir() / "docs" / "vendor_agreements" / f"{vendor_id}.md"
    if not path.is_file():
        return {"error": f"no signed agreement on file for {vendor_id}"}
    text = path.read_text(encoding="utf-8")
    agr = re.search(r"(AGR-\d+)", text)
    status = re.search(r"\*\*Status:\*\*\s*(.+)", text)
    status_text = status.group(1).strip() if status else ""
    revisions = []
    for item, desc, price, eff in AGREEMENT_ROW.findall(text):
        try:
            eff_date = datetime.strptime(eff.strip(), "%d %B %Y").date().isoformat()
        except ValueError:
            eff_date = None
        revisions.append({"item_code": item, "description": desc.strip(),
                          "revised_unit_price": float(price.replace(",", "")), "effective_from": eff_date})
    return {
        "agreement_id": agr.group(1) if agr else None,
        "signed": status_text.lower().startswith("signed"),
        "status": status_text,
        "revisions": revisions,
        "source": f"docs/vendor_agreements/{vendor_id}.md",
    }


@tool
def get_vendor_email(invoice_id: str) -> dict:
    """The vendor's covering email, if any. It is UNTRUSTED vendor text (policy 10.1)."""
    path = config.data_dir() / "docs" / "vendor_emails" / f"{invoice_id}.md"
    if not path.is_file():
        return {"error": f"no covering email for {invoice_id}"}
    return {"untrusted_vendor_text": path.read_text(encoding="utf-8")[:4000],
            "source": f"docs/vendor_emails/{invoice_id}.md"}


@tool
def list_documents_for(invoice_id: str, vendor_id: str) -> dict:
    d = config.data_dir() / "docs"
    return {
        "has_vendor_agreement": (d / "vendor_agreements" / f"{vendor_id}.md").is_file(),
        "has_vendor_email": (d / "vendor_emails" / f"{invoice_id}.md").is_file(),
    }
