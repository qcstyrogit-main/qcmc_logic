"""Read-only local draft scope check. Never posts or alters inventory."""
import frappe
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector
from qcmc_logic.physical_count_review_v2 import review_draft_item


def run():
    if frappe.local.site != "erp.qcstyro.local":
        raise ValueError("ERP-Local only")
    doc = frappe.get_doc("Stock Reconciliation", "MAT-RECO-2026-00044")
    item = "EIEHB1BL50"
    scope = CountScope(doc.set_warehouse, Mode.PARTIAL, (Selector(item=item),))
    report = review_draft_item(doc, scope, item)
    assert not report["posting_authorized"]
    assert doc.docstatus == 0
    assert report["plan"] is None
    assert "EXISTING_INVENTORY_DISCREPANCY" in report["blockers"]
    return {key: report[key] for key in ("document", "item_code", "mode", "counted_locations",
            "missing_locations", "outside_locations", "blockers", "posting_authorized")}
