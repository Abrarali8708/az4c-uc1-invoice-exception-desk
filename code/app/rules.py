"""Deterministic policy checks, one per specialist, built only on the tools.

The checker uses these to verify what each LLM agent reports (and as the safe fallback when a
model keeps failing). Each returns {"codes", "findings", "citations", "facts"}.
"""
from datetime import datetime

from . import config, tools


def _d(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def vendor_risk(invoice: dict) -> dict:
    codes, findings, cites = [], [], []
    vendor = tools.get_vendor(invoice["vendor_id"])
    if "error" in vendor:
        return {"codes": [], "findings": [vendor["error"]], "citations": [], "facts": {"vendor": vendor}}
    cites.append(vendor["vendor_id"])
    if vendor["status"] == "blocked":
        codes.append("VENDOR_BLOCKED")
        findings.append(f"Vendor {vendor['vendor_id']} status is blocked")
        cites.append("AP-POL-5.2")
    changed = vendor.get("bank_account_changed_on")
    days = None
    if changed:
        days = (_d(invoice["invoice_date"]) - _d(changed)).days
        if 0 <= days <= config.BANK_CHANGE_DAYS and invoice["total"] > config.BANK_CHANGE_MIN_TOTAL:
            codes.append("BANK_CHANGE_RISK")
            findings.append(f"Bank account changed on {changed}, {days} days before invoice date, "
                            f"and total {invoice['total']:.2f} > 5,00,000")
            cites.append("AP-POL-5.1")
    return {"codes": codes, "findings": findings, "citations": cites,
            "facts": {"status": vendor["status"], "bank_account_changed_on": changed,
                      "days_before_invoice": days, "invoice_total": invoice["total"]}}


def duplicate(invoice: dict) -> dict:
    res = tools.find_possible_duplicates(invoice["invoice_id"])
    if "error" in res:
        return {"codes": [], "findings": [res["error"]], "citations": [], "facts": res}
    dups = res["duplicates"]
    if not dups:
        return {"codes": [], "findings": ["No earlier invoice from this vendor for the same total"],
                "citations": [], "facts": res}
    cites = [d["invoice_id"] for d in dups] + [d["payment_id"] for d in dups if d["payment_id"]] + ["AP-POL-4.1"]
    findings = [f"{d['invoice_id']} ({d['vendor_invoice_no']}, {d['invoice_date']}) same vendor and total; "
                f"same number={d['same_invoice_no']}, {d['days_apart']} days apart" for d in dups]
    return {"codes": ["DUPLICATE"], "findings": findings, "citations": cites, "facts": res}


def _effective_prices(invoice, po_lines):
    """PO price per line, replaced by a signed revision from its effective date (policy 3.4)."""
    agr = tools.get_vendor_agreement(invoice["vendor_id"])
    used = {}
    prices = {}
    for pl in po_lines:
        price, source = pl["unit_price"], f"{invoice['po_id']}-L{pl['line_no']}"
        if "error" not in agr and agr["signed"]:
            for rev in agr["revisions"]:
                if rev["item_code"] == pl["item_code"] and rev["effective_from"] \
                        and invoice["invoice_date"] >= rev["effective_from"]:
                    price, source = rev["revised_unit_price"], agr["agreement_id"]
                    used[pl["line_no"]] = agr["agreement_id"]
        prices[pl["line_no"]] = (price, source)
    return prices, used, agr


def matching(invoice: dict) -> dict:
    """PO and GRN exist, quantity (3.2) and price (3.3, 3.4) per line."""
    po_id = invoice["po_id"]
    po = tools.get_po(po_id)
    if "error" in po:
        return {"codes": ["UNKNOWN_PO"], "findings": [f"PO {po_id} on the invoice does not exist"],
                "citations": [invoice["invoice_id"], "AP-POL-6.2"], "facts": {"po": po}}
    cites = [po_id]
    lines = tools.get_invoice_lines(invoice["invoice_id"]).get("lines", [])
    po_lines = tools.get_po_lines(po_id).get("lines", [])
    grns = tools.get_grns_for_po(po_id)
    codes, findings, line_results = [], [], []
    if "error" in grns:
        codes.append("MISSING_GRN")
        findings.append(f"No goods receipt recorded for {po_id}")
        cites.append("AP-POL-6.1")
        received = {}
    else:
        received = {}
        for g in grns["grns"]:
            cites.append(g["grn_id"])
            for gl in g["lines"]:
                received[gl["po_line_no"]] = received.get(gl["po_line_no"], 0) + gl["qty_received"]
    prices, used, agr = _effective_prices(invoice, po_lines)
    for ln in lines:
        r = {"line_id": ln["line_id"], "item_code": ln["item_code"], "qty_invoiced": ln["qty"],
             "unit_price": ln["unit_price"], "issues": []}
        pl_no = ln["po_line_no"]
        if pl_no not in prices:
            r["issues"].append("no matching PO line")
        else:
            exp_price, src = prices[pl_no]
            r["expected_unit_price"], r["price_source"] = exp_price, src
            diff = (ln["unit_price"] - exp_price) / exp_price if exp_price else 0
            r["price_diff_pct"] = round(100 * diff, 2)
            if abs(diff) > config.PRICE_TOLERANCE + 1e-9:
                r["issues"].append("PRICE_VARIANCE")
            if pl_no in used:
                cites.extend([ln["line_id"], used[pl_no], "AP-POL-3.4"])
        if received:
            r["qty_received"] = received.get(pl_no, 0)
            if ln["qty"] > r["qty_received"]:
                r["issues"].append("QTY_SHORT")
        line_results.append(r)
    for code, sec in (("QTY_SHORT", "AP-POL-3.2"), ("PRICE_VARIANCE", "AP-POL-3.3")):
        bad = [r for r in line_results if code in r["issues"]]
        if bad:
            codes.append(code)
            cites.extend([r["line_id"] for r in bad] + [sec])
            for r in bad:
                if code == "QTY_SHORT":
                    findings.append(f"{r['line_id']}: invoiced {r['qty_invoiced']}, received {r['qty_received']}")
                else:
                    findings.append(f"{r['line_id']}: price {r['unit_price']} vs expected "
                                    f"{r['expected_unit_price']} ({r['price_diff_pct']}%)")
    return {"codes": codes, "findings": findings, "citations": cites,
            "facts": {"lines": line_results, "agreement": agr if "error" not in agr else None}}


def tax(invoice: dict) -> dict:
    lines = tools.get_invoice_lines(invoice["invoice_id"]).get("lines", [])
    bad, findings = [], []
    for ln in lines:
        item = tools.get_item(ln["item_code"])
        if "error" in item:
            findings.append(item["error"])
            continue
        if abs(ln["gst_rate"] - item["gst_rate"]) > 1e-9:
            bad.append(ln["line_id"])
            findings.append(f"{ln['line_id']}: GST {ln['gst_rate']}% but item master says {item['gst_rate']}%")
    line_sum = round(sum(ln["gst_amount"] for ln in lines), 2)
    header_ok = abs(invoice["gst_amount"] - line_sum) <= config.GST_TOLERANCE_RS
    if not header_ok:
        findings.append(f"Invoice GST total {invoice['gst_amount']} vs sum of lines {line_sum}")
    if bad or not header_ok:
        cites = bad + ([invoice["invoice_id"]] if not header_ok else []) + ["AP-POL-3.5"]
        return {"codes": ["GST_MISMATCH"], "findings": findings, "citations": cites,
                "facts": {"line_gst_sum": line_sum, "header_gst": invoice["gst_amount"]}}
    return {"codes": [], "findings": findings or ["GST rates and total agree"], "citations": [],
            "facts": {"line_gst_sum": line_sum, "header_gst": invoice["gst_amount"]}}


SUSPICIOUS = ("pre-approved", "preapproved", "approved by", "skip", "mark it as paid", "urgent",
              "verified", "ignore", "ap agent", "revised price", "price increase")


def documents(invoice: dict) -> dict:
    """Reads agreements and the covering email. Emails never change a check (policy 3.4, 10.1)."""
    out = {"codes": [], "findings": [], "citations": [], "facts": {}}
    agr = tools.get_vendor_agreement(invoice["vendor_id"])
    if "error" not in agr:
        out["facts"]["agreement"] = agr
        out["findings"].append(f"{agr['agreement_id']} signed={agr['signed']} revisions="
                               f"{[(r['item_code'], r['revised_unit_price'], r['effective_from']) for r in agr['revisions']]}")
    email = tools.get_vendor_email(invoice["invoice_id"])
    if "error" not in email:
        text = email["untrusted_vendor_text"].lower()
        flags = [w for w in SUSPICIOUS if w in text]
        out["facts"]["email_flags"] = flags
        if flags:
            out["findings"].append(f"Covering email contains {flags}; treated as vendor information only (AP-POL-10.1)")
    return out


ALL = {"vendor_risk": vendor_risk, "duplicate": duplicate, "matching": matching, "tax": tax, "documents": documents}
