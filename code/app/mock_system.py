"""Writes the final decision to the mock ERP (mock_system/ at the repository root)."""
import json
from datetime import datetime, timezone

from . import config

STATUS = {"pay": "released_for_payment", "hold": "on_hold", "escalate": "escalated_to_ap_manager"}


def save(result: dict, invoice: dict, results: dict) -> list:
    root = config.mock_system_dir()
    root.mkdir(parents=True, exist_ok=True)
    record = {"invoice_id": invoice["invoice_id"], "status": STATUS[result["decision"]],
              "decision": result["decision"], "reason": result["reason_code"],
              "other_reasons": result["other_reasons"], "amount": result["amount"],
              "needs_human": result["needs_human"], "trace_id": result["trace_id"],
              "time": datetime.now(timezone.utc).isoformat()}
    with open(root / "erp_payment_status.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    written = [str(root / "erp_payment_status.jsonl")]
    if result["decision"] == "hold":  # policy 9.1: tell the vendor; escalations stay internal
        out = root / "outbox"
        out.mkdir(exist_ok=True)
        path = out / f"{invoice['invoice_id']}.md"
        path.write_text(_hold_email(result, invoice), encoding="utf-8")
        written.append(str(path))
    return written


WHAT_TO_SEND = {"QTY_SHORT": "a credit note for the quantity not received, or proof of delivery",
                "PRICE_VARIANCE": "a corrected invoice at the agreed price, or a credit note for the difference",
                "GST_MISMATCH": "a corrected invoice with the right GST rate and total",
                "MISSING_GRN": "proof of delivery (signed delivery challan) so stores can post the goods receipt"}


def _hold_email(result: dict, invoice: dict) -> str:
    rows = []
    for ln in result.get("lines", []):
        if "QTY_SHORT" in ln.get("issues", []):
            rows.append(f"| {ln['line_id']} | Quantity | {ln['qty_received']} received | {ln['qty_invoiced']} |")
        if "PRICE_VARIANCE" in ln.get("issues", []):
            rows.append(f"| {ln['line_id']} | Unit price | ₹{ln['expected_unit_price']:,.2f} | ₹{ln['unit_price']:,.2f} |")
    table = ("| Line | Check | What we expected | What you invoiced |\n|---|---|---|---|\n" + "\n".join(rows)
             if rows else f"Details: {result['reason']}")
    asks = "; ".join(WHAT_TO_SEND[c] for c in [result["reason_code"], *result["other_reasons"]] if c in WHAT_TO_SEND)
    return (f"**To:** vendor {invoice['vendor_id']}\n**Subject:** Invoice {invoice['vendor_invoice_no']} "
            f"({invoice['invoice_id']}) is on hold\n\nDear Accounts Team,\n\nYour invoice {invoice['vendor_invoice_no']} "
            f"dated {invoice['invoice_date']} for ₹{invoice['total']:,.2f} against {invoice['po_id']} is on hold "
            f"({result['reason_code']}).\n\n{table}\n\nPlease send: {asks}.\n\nRegards,\nAccounts Payable, "
            f"Kestrel Auto Components Pvt Ltd\n")
